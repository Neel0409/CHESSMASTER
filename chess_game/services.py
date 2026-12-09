"""
Chess engine, rule validation (python-chess), Stockfish integration + fallback AI,
clock management, ELO rating calculation, and player statistics updates.
"""
from __future__ import annotations

import math
import os
import random
import shutil
from typing import Any, Optional

import chess
import chess.engine
import chess.pgn
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from accounts.models import PlayerStatistics, RatingHistory

from .models import STARTING_FEN, ChessGame, ChessMove

User = get_user_model()

PIECE_VALUES = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 330,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 20000,
}

# Piece-square tables from White's perspective (rank 8 at index 0 -> rank 1 at index 7)
PAWN_PST = [
    0, 0, 0, 0, 0, 0, 0, 0,
    50, 50, 50, 50, 50, 50, 50, 50,
    10, 10, 20, 30, 30, 20, 10, 10,
    5, 5, 10, 25, 25, 10, 5, 5,
    0, 0, 0, 20, 20, 0, 0, 0,
    5, -5, -10, 0, 0, -10, -5, 5,
    5, 10, 10, -20, -20, 10, 10, 5,
    0, 0, 0, 0, 0, 0, 0, 0,
]

KNIGHT_PST = [
    -50, -40, -30, -30, -30, -30, -40, -50,
    -40, -20, 0, 0, 0, 0, -20, -40,
    -30, 0, 10, 15, 15, 10, 0, -30,
    -30, 5, 15, 20, 20, 15, 5, -30,
    -30, 0, 15, 20, 20, 15, 0, -30,
    -30, 5, 10, 15, 15, 10, 5, -30,
    -40, -20, 0, 5, 5, 0, -20, -40,
    -50, -40, -30, -30, -30, -30, -40, -50,
]

BISHOP_PST = [
    -20, -10, -10, -10, -10, -10, -10, -20,
    -10, 0, 0, 0, 0, 0, 0, -10,
    -10, 0, 5, 10, 10, 5, 0, -10,
    -10, 5, 5, 10, 10, 5, 5, -10,
    -10, 0, 10, 10, 10, 10, 0, -10,
    -10, 10, 10, 10, 10, 10, 10, -10,
    -10, 5, 0, 0, 0, 0, 5, -10,
    -20, -10, -10, -10, -10, -10, -10, -20,
]

ROOK_PST = [
    0, 0, 0, 0, 0, 0, 0, 0,
    5, 10, 10, 10, 10, 10, 10, 5,
    -5, 0, 0, 0, 0, 0, 0, -5,
    -5, 0, 0, 0, 0, 0, 0, -5,
    -5, 0, 0, 0, 0, 0, 0, -5,
    -5, 0, 0, 0, 0, 0, 0, -5,
    -5, 0, 0, 0, 0, 0, 0, -5,
    0, 0, 0, 5, 5, 0, 0, 0,
]

QUEEN_PST = [
    -20, -10, -10, -5, -5, -10, -10, -20,
    -10, 0, 0, 0, 0, 0, 0, -10,
    -10, 0, 5, 5, 5, 5, 0, -10,
    -5, 0, 5, 5, 5, 5, 0, -5,
    0, 0, 5, 5, 5, 5, 0, -5,
    -10, 5, 5, 5, 5, 5, 0, -10,
    -10, 0, 5, 0, 0, 0, 0, -10,
    -20, -10, -10, -5, -5, -10, -10, -20,
]

KING_PST = [
    -30, -40, -40, -50, -50, -40, -40, -30,
    -30, -40, -40, -50, -50, -40, -40, -30,
    -30, -40, -40, -50, -50, -40, -40, -30,
    -30, -40, -40, -50, -50, -40, -40, -30,
    -20, -30, -30, -40, -40, -30, -30, -20,
    -10, -20, -20, -20, -20, -20, -20, -10,
    20, 20, 0, 0, 0, 0, 20, 20,
    20, 30, 10, 0, 0, 10, 30, 20,
]

PST_MAP = {
    chess.PAWN: PAWN_PST,
    chess.KNIGHT: KNIGHT_PST,
    chess.BISHOP: BISHOP_PST,
    chess.ROOK: ROOK_PST,
    chess.QUEEN: QUEEN_PST,
    chess.KING: KING_PST,
}


def resolve_stockfish_path() -> str:
    """Return configured or PATH-discovered Stockfish executable path if it exists."""
    configured = getattr(settings, "STOCKFISH_PATH", "") or os.environ.get("STOCKFISH_PATH", "")
    configured = configured.strip()
    if configured and os.path.isfile(configured):
        return configured
    discovered = shutil.which("stockfish")
    if discovered and os.path.isfile(discovered):
        return discovered
    return ""


def get_engine_status() -> dict[str, Any]:
    """Check whether Stockfish is actually available without pretending it is."""
    path = resolve_stockfish_path()
    if not path:
        return {
            "stockfish_available": False,
            "stockfish_path": "",
            "engine_name": "ChessMaster Built-in Search Engine (Fallback)",
            "message": (
                "Stockfish executable is not configured or not found on PATH. "
                "Set STOCKFISH_PATH in your .env file to enable Stockfish. "
                "Using built-in alpha-beta minimax chess engine."
            ),
        }
    try:
        engine = chess.engine.SimpleEngine.popen_uci(path)
        name = engine.id.get("name", "Stockfish")
        engine.quit()
        return {
            "stockfish_available": True,
            "stockfish_path": path,
            "engine_name": name,
            "message": f"Stockfish active ({name}).",
        }
    except Exception as exc:
        return {
            "stockfish_available": False,
            "stockfish_path": path,
            "engine_name": "ChessMaster Built-in Search Engine (Fallback)",
            "message": (
                f"Stockfish executable at '{path}' failed to start ({exc}). "
                "Using built-in alpha-beta minimax chess engine."
            ),
        }


def _evaluate_board(board: chess.Board) -> int:
    """Static evaluation in centipawns from White's perspective."""
    if board.is_checkmate():
        return -99999 if board.turn == chess.WHITE else 99999
    if board.is_stalemate() or board.is_insufficient_material():
        return 0

    score = 0
    for square, piece in board.piece_map().items():
        val = PIECE_VALUES[piece.piece_type]
        pst = PST_MAP[piece.piece_type]
        # python-chess square 0 is a1 (rank 0, file 0). PST index 0 is a8 (rank 7, file 0).
        rank = chess.square_rank(square)
        file_idx = chess.square_file(square)
        pst_idx = (7 - rank) * 8 + file_idx if piece.color == chess.WHITE else rank * 8 + file_idx
        positional = pst[pst_idx]
        if piece.color == chess.WHITE:
            score += val + positional
        else:
            score -= val + positional
    return score


def _order_moves(board: chess.Board) -> list[chess.Move]:
    """Order legal moves to improve alpha-beta pruning."""
    def move_score(move: chess.Move) -> int:
        s = 0
        if board.is_capture(move):
            captured = board.piece_at(move.to_square)
            attacker = board.piece_at(move.from_square)
            cap_val = PIECE_VALUES[captured.piece_type] if captured else 100
            att_val = PIECE_VALUES[attacker.piece_type] if attacker else 100
            s += 1000 + cap_val - (att_val // 10)
        if move.promotion:
            s += 900 + PIECE_VALUES.get(move.promotion, 0)
        if board.gives_check(move):
            s += 300
        return s

    return sorted(board.legal_moves, key=move_score, reverse=True)


def _alphabeta(board: chess.Board, depth: int, alpha: int, beta: int, maximizing: bool) -> int:
    if depth == 0 or board.is_game_over(claim_draw=False):
        eval_score = _evaluate_board(board)
        # Prefer quicker mates
        if eval_score > 90000:
            eval_score += depth * 10
        elif eval_score < -90000:
            eval_score -= depth * 10
        return eval_score

    moves = _order_moves(board)
    if maximizing:
        best = -math.inf
        for move in moves:
            board.push(move)
            val = _alphabeta(board, depth - 1, alpha, beta, False)
            board.pop()
            if val > best:
                best = val
            if best > alpha:
                alpha = int(best)
            if alpha >= beta:
                break
        return int(best)
    else:
        best = math.inf
        for move in moves:
            board.push(move)
            val = _alphabeta(board, depth - 1, alpha, beta, True)
            board.pop()
            if val < best:
                best = val
            if best < beta:
                beta = int(best)
            if alpha >= beta:
                break
        return int(best)


def _choose_ai_move_fallback(board: chess.Board, difficulty: str) -> chess.Move:
    legal_moves = _order_moves(board)
    if not legal_moves:
        raise ValueError("No legal moves available.")

    if difficulty == ChessGame.Difficulty.EASY:
        # Depth-1 evaluation with randomized selection among top 4 legal moves
        scored: list[tuple[int, chess.Move]] = []
        maximizing = board.turn == chess.WHITE
        for move in legal_moves:
            board.push(move)
            val = _evaluate_board(board)
            board.pop()
            scored.append((val, move))
        scored.sort(key=lambda item: item[0], reverse=maximizing)
        top_candidates = [m for _, m in scored[: min(4, len(scored))]]
        return random.choice(top_candidates)

    depth = 2 if difficulty == ChessGame.Difficulty.MEDIUM else 3
    maximizing = board.turn == chess.WHITE
    best_moves: list[chess.Move] = []
    best_score = -10**9 if maximizing else 10**9

    for move in legal_moves:
        board.push(move)
        score = _alphabeta(board, depth - 1, -10**9, 10**9, not maximizing)
        board.pop()
        if maximizing:
            if score > best_score:
                best_score = score
                best_moves = [move]
            elif score == best_score:
                best_moves.append(move)
        else:
            if score < best_score:
                best_score = score
                best_moves = [move]
            elif score == best_score:
                best_moves.append(move)

    return random.choice(best_moves)


def choose_ai_move(board: chess.Board, difficulty: str) -> tuple[chess.Move, str]:
    """
    Pick a legal AI move using Stockfish when available, otherwise fallback engine.
    Returns (chess.Move, engine_label).
    """
    if board.is_game_over():
        raise ValueError("Game is already over.")

    stockfish_path = resolve_stockfish_path()
    if stockfish_path:
        skill_map = {
            ChessGame.Difficulty.EASY: (2, 0.15),
            ChessGame.Difficulty.MEDIUM: (10, 0.45),
            ChessGame.Difficulty.HARD: (20, 1.0),
        }
        skill_level, time_limit = skill_map.get(difficulty, (10, 0.45))
        engine = None
        try:
            engine = chess.engine.SimpleEngine.popen_uci(stockfish_path)
            try:
                engine.configure({"Skill Level": skill_level})
            except Exception:
                pass
            result = engine.play(board, chess.engine.Limit(time=time_limit))
            if result.move and result.move in board.legal_moves:
                engine_name = engine.id.get("name", "Stockfish")
                return result.move, engine_name
        except Exception:
            pass
        finally:
            if engine is not None:
                try:
                    engine.quit()
                except Exception:
                    pass

    move = _choose_ai_move_fallback(board, difficulty)
    return move, "ChessMaster Fallback Engine"


def _build_pgn(game: ChessGame) -> str:
    pgn_game = chess.pgn.Game()
    pgn_game.headers["Event"] = f"CHESSMASTER {game.get_game_mode_display()}"
    pgn_game.headers["Site"] = "CHESSMASTER"
    pgn_game.headers["Date"] = game.start_time.strftime("%Y.%m.%d") if game.start_time else "????.??.??"
    pgn_game.headers["White"] = game.white_player.username if game.white_player else (
        "AI" if game.ai_color == "white" else "White"
    )
    pgn_game.headers["Black"] = game.black_player.username if game.black_player else (
        "AI" if game.ai_color == "black" else "Black"
    )
    pgn_game.headers["Result"] = game.result

    node = pgn_game
    for mv in game.moves.order_by("ply_number"):
        node = node.add_variation(chess.Move.from_uci(mv.uci))
    return str(pgn_game)


def _fen_position_key(fen: str) -> str:
    """Return piece-placement + active-color + castling + en-passant key for repetition detection."""
    return " ".join(fen.split(" ")[:4])


def _detect_board_outcome(
    board: chess.Board, game: Optional[ChessGame] = None
) -> tuple[bool, str, str, str]:
    """
    Returns (is_over, result, termination_reason, winner_color).
    """
    if board.is_checkmate():
        winner_color = "white" if board.turn == chess.BLACK else "black"
        result = "1-0" if winner_color == "white" else "0-1"
        return True, result, "checkmate", winner_color
    if board.is_stalemate():
        return True, "1/2-1/2", "stalemate", "draw"
    if board.is_insufficient_material():
        return True, "1/2-1/2", "insufficient_material", "draw"
    if board.is_seventyfive_moves() or board.can_claim_fifty_moves():
        return True, "1/2-1/2", "fifty_moves", "draw"
    if board.is_fivefold_repetition() or board.can_claim_threefold_repetition():
        return True, "1/2-1/2", "threefold_repetition", "draw"

    if game is not None:
        current_key = _fen_position_key(board.fen())
        prior_moves = list(game.moves.order_by("ply_number").values_list("uci", "fen_after"))
        if prior_moves:
            count = 0
            # Include standard starting position if the game began from STARTING_FEN
            try:
                start_board = chess.Board()
                if chess.Move.from_uci(prior_moves[0][0]) in start_board.legal_moves:
                    if _fen_position_key(STARTING_FEN) == current_key:
                        count += 1
            except ValueError:
                pass
            for _, fen_after in prior_moves:
                if _fen_position_key(fen_after) == current_key:
                    count += 1
            if count >= 3:
                return True, "1/2-1/2", "threefold_repetition", "draw"

    return False, "*", "", ""


def _compute_captured_pieces(board: chess.Board) -> tuple[list[str], list[str], int]:
    """
    Compare current board pieces to starting army to compute captured pieces.
    Note: accounts for pawn promotions gracefully by flooring difference at 0.
    """
    starting_counts = {
        chess.QUEEN: 1,
        chess.ROOK: 2,
        chess.BISHOP: 2,
        chess.KNIGHT: 2,
        chess.PAWN: 8,
    }
    symbol_map = {
        chess.QUEEN: "q",
        chess.ROOK: "r",
        chess.BISHOP: "b",
        chess.KNIGHT: "n",
        chess.PAWN: "p",
    }
    captured_by_white: list[str] = []  # Black pieces missing
    captured_by_black: list[str] = []  # White pieces missing
    white_material = 0
    black_material = 0

    for piece_type, start_cnt in starting_counts.items():
        w_cnt = len(board.pieces(piece_type, chess.WHITE))
        b_cnt = len(board.pieces(piece_type, chess.BLACK))
        white_material += w_cnt * (PIECE_VALUES[piece_type] // 100)
        black_material += b_cnt * (PIECE_VALUES[piece_type] // 100)

        for _ in range(max(0, start_cnt - b_cnt)):
            captured_by_white.append(symbol_map[piece_type])
        for _ in range(max(0, start_cnt - w_cnt)):
            captured_by_black.append(symbol_map[piece_type].upper())

    return captured_by_white, captured_by_black, white_material - black_material


def get_legal_moves_map(board: chess.Board) -> dict[str, list[dict[str, str]]]:
    """Map source square ('e2') -> list of legal destinations with UCI and promotion."""
    mapping: dict[str, list[dict[str, str]]] = {}
    for move in board.legal_moves:
        src = chess.square_name(move.from_square)
        dst = chess.square_name(move.to_square)
        promo = chess.piece_symbol(move.promotion) if move.promotion else ""
        mapping.setdefault(src, []).append(
            {"to": dst, "uci": move.uci(), "promotion": promo}
        )
    return mapping


def apply_game_outcome_stats(game: ChessGame) -> None:
    """
    Idempotently update PlayerStatistics and ELO RatingHistory for completed games.
    Abandoned or unfinished games never modify ratings or completed match statistics.
    """
    if game.stats_applied or game.status != ChessGame.Status.COMPLETED:
        return

    with transaction.atomic():
        locked_game = ChessGame.objects.select_for_update().get(pk=game.pk)
        if locked_game.stats_applied or locked_game.status != ChessGame.Status.COMPLETED:
            return

        if locked_game.game_mode == ChessGame.GameMode.AI:
            human = locked_game.white_player or locked_game.black_player
            if human:
                stats, _ = PlayerStatistics.objects.select_for_update().get_or_create(user=human)
                human_color = "white" if locked_game.white_player_id == human.id else "black"
                stats.total_games += 1
                stats.ai_games += 1
                if locked_game.winner_color == "draw":
                    stats.draws += 1
                    stats.current_streak = 0
                elif locked_game.winner_color == human_color:
                    stats.wins += 1
                    stats.ai_wins += 1
                    stats.current_streak = max(1, stats.current_streak + 1)
                    stats.best_streak = max(stats.best_streak, stats.current_streak)
                else:
                    stats.losses += 1
                    stats.current_streak = 0
                stats.save()

        elif (
            locked_game.game_mode == ChessGame.GameMode.ONLINE
            and locked_game.white_player
            and locked_game.black_player
            and locked_game.white_player_id != locked_game.black_player_id
        ):
            w_stats, _ = PlayerStatistics.objects.select_for_update().get_or_create(
                user=locked_game.white_player
            )
            b_stats, _ = PlayerStatistics.objects.select_for_update().get_or_create(
                user=locked_game.black_player
            )

            w_stats.total_games += 1
            w_stats.online_games += 1
            b_stats.total_games += 1
            b_stats.online_games += 1

            if locked_game.winner_color == "white":
                s_white, s_black = 1.0, 0.0
                w_stats.wins += 1
                w_stats.online_wins += 1
                w_stats.current_streak = max(1, w_stats.current_streak + 1)
                w_stats.best_streak = max(w_stats.best_streak, w_stats.current_streak)
                b_stats.losses += 1
                b_stats.current_streak = 0
            elif locked_game.winner_color == "black":
                s_white, s_black = 0.0, 1.0
                b_stats.wins += 1
                b_stats.online_wins += 1
                b_stats.current_streak = max(1, b_stats.current_streak + 1)
                b_stats.best_streak = max(b_stats.best_streak, b_stats.current_streak)
                w_stats.losses += 1
                w_stats.current_streak = 0
            else:
                s_white, s_black = 0.5, 0.5
                w_stats.draws += 1
                b_stats.draws += 1
                w_stats.current_streak = 0
                b_stats.current_streak = 0

            if locked_game.is_rated:
                rw = w_stats.rating
                rb = b_stats.rating
                expected_w = 1.0 / (1.0 + 10 ** ((rb - rw) / 400.0))
                expected_b = 1.0 - expected_w
                k_w = 24 if rw >= 2000 else 32
                k_b = 24 if rb >= 2000 else 32
                new_rw = max(100, round(rw + k_w * (s_white - expected_w)))
                new_rb = max(100, round(rb + k_b * (s_black - expected_b)))

                w_stats.rating = new_rw
                w_stats.best_rating = max(w_stats.best_rating, new_rw)
                b_stats.rating = new_rb
                b_stats.best_rating = max(b_stats.best_rating, new_rb)

                RatingHistory.objects.create(
                    user=locked_game.white_player,
                    game=locked_game,
                    rating_before=rw,
                    rating_after=new_rw,
                    delta=new_rw - rw,
                )
                RatingHistory.objects.create(
                    user=locked_game.black_player,
                    game=locked_game,
                    rating_before=rb,
                    rating_after=new_rb,
                    delta=new_rb - rb,
                )

            w_stats.save()
            b_stats.save()

        locked_game.stats_applied = True
        locked_game.save(update_fields=["stats_applied"])


def _finalize_game_locked(
    game: ChessGame,
    result: str,
    termination_reason: str,
    winner_color: str,
) -> None:
    game.status = ChessGame.Status.COMPLETED
    game.result = result
    game.termination_reason = termination_reason
    game.winner_color = winner_color
    game.draw_offered_by = ""
    game.end_time = timezone.now()
    if winner_color == "white":
        game.winner = game.white_player
    elif winner_color == "black":
        game.winner = game.black_player
    else:
        game.winner = None
    game.pgn_text = _build_pgn(game)
    game.save()

    # Sync associated multiplayer room if any
    if hasattr(game, "room") and game.room:
        room = game.room
        room.status = room.Status.FINISHED
        room.save(update_fields=["status", "updated_at"])

    apply_game_outcome_stats(game)


def submit_move(
    game_id: Any,
    user: Optional[User] = None,
    uci: str = "",
    from_square: str = "",
    to_square: str = "",
    promotion: str = "",
    is_ai_move: bool = False,
) -> tuple[ChessGame, Optional[ChessMove]]:
    """
    Validate and apply a chess move atomically using python-chess.
    Raises ValueError for illegal moves/invalid state, PermissionError for unauthorized turns.
    """
    with transaction.atomic():
        game = ChessGame.objects.select_for_update().get(pk=game_id)

        if game.status != ChessGame.Status.ACTIVE:
            raise ValueError("Game is not active.")

        board = chess.Board(game.current_fen)
        current_turn_color = "white" if board.turn == chess.WHITE else "black"

        # Turn & authorization checks
        if game.game_mode == ChessGame.GameMode.ONLINE:
            if not user or not user.is_authenticated:
                raise PermissionError("Authentication required for online moves.")
            expected_user = game.white_player if current_turn_color == "white" else game.black_player
            if expected_user != user:
                raise PermissionError("It is not your turn.")
        elif game.game_mode == ChessGame.GameMode.AI:
            if is_ai_move:
                if current_turn_color != game.ai_color:
                    raise PermissionError("It is not the AI's turn.")
            else:
                if current_turn_color == game.ai_color:
                    raise PermissionError("It is the AI's turn.")
                if game.created_by and user != game.created_by:
                    raise PermissionError("You are not authorized to move in this AI game.")
        elif game.game_mode == ChessGame.GameMode.LOCAL:
            if game.created_by and user != game.created_by:
                raise PermissionError("You are not authorized to move in this game.")

        # Parse UCI move
        move_uci = uci.strip().lower()
        if not move_uci and from_square and to_square:
            move_uci = f"{from_square.strip().lower()}{to_square.strip().lower()}{promotion.strip().lower()}"

        if not move_uci or len(move_uci) not in (4, 5):
            raise ValueError("Invalid move format.")

        # Check if pawn promotion is missing
        if len(move_uci) == 4:
            try:
                src_sq = chess.parse_square(move_uci[:2])
                dst_sq = chess.parse_square(move_uci[2:4])
            except ValueError as exc:
                raise ValueError("Invalid square coordinates.") from exc
            piece = board.piece_at(src_sq)
            if piece and piece.piece_type == chess.PAWN:
                dst_rank = chess.square_rank(dst_sq)
                if (piece.color == chess.WHITE and dst_rank == 7) or (
                    piece.color == chess.BLACK and dst_rank == 0
                ):
                    if chess.Move(src_sq, dst_sq, promotion=chess.QUEEN) in board.legal_moves:
                        raise ValueError("Promotion piece required (q, r, b, n).")

        try:
            move = chess.Move.from_uci(move_uci)
        except ValueError as exc:
            raise ValueError("Invalid UCI move syntax.") from exc

        if move not in board.legal_moves:
            raise ValueError(f"Illegal move: {move_uci}")

        # Handle chess clock for timed games
        now = timezone.now()
        if game.time_control_seconds > 0 and game.last_move_at is not None and game.moves.exists():
            elapsed = max(0.0, (now - game.last_move_at).total_seconds())
            if current_turn_color == "white":
                game.white_time_remaining -= elapsed
                if game.white_time_remaining <= 0:
                    game.white_time_remaining = 0.0
                    _finalize_game_locked(game, "0-1", "timeout", "black")
                    return game, None
                game.white_time_remaining += game.increment_seconds
            else:
                game.black_time_remaining -= elapsed
                if game.black_time_remaining <= 0:
                    game.black_time_remaining = 0.0
                    _finalize_game_locked(game, "1-0", "timeout", "white")
                    return game, None
                game.black_time_remaining += game.increment_seconds

        # Gather move metadata before push
        is_capture = board.is_capture(move)
        san = board.san(move)
        move_number = board.fullmove_number
        ply_number = game.moves.count() + 1

        board.push(move)

        is_check = board.is_check()
        is_checkmate = board.is_checkmate()
        new_fen = board.fen()

        chess_move = ChessMove.objects.create(
            game=game,
            ply_number=ply_number,
            move_number=move_number,
            player_color=current_turn_color,
            played_by=None if is_ai_move else (user if user and user.is_authenticated else None),
            from_square=chess.square_name(move.from_square),
            to_square=chess.square_name(move.to_square),
            promotion=chess.piece_symbol(move.promotion) if move.promotion else "",
            uci=move.uci(),
            san=san,
            fen_after=new_fen,
            is_capture=is_capture,
            is_check=is_check,
            is_checkmate=is_checkmate,
        )

        game.current_fen = new_fen
        game.turn = "white" if board.turn == chess.WHITE else "black"
        game.draw_offered_by = ""
        game.last_move_at = now

        is_over, result, reason, winner_color = _detect_board_outcome(board, game=game)
        if is_over:
            _finalize_game_locked(game, result, reason, winner_color)
        else:
            game.pgn_text = _build_pgn(game)
            game.save()

    return game, chess_move


def execute_ai_turn(game_id: Any) -> Optional[ChessMove]:
    """If it is the AI's turn on an active AI game, compute and apply a legal move."""
    game = ChessGame.objects.get(pk=game_id)
    if game.game_mode != ChessGame.GameMode.AI or game.status != ChessGame.Status.ACTIVE:
        return None
    board = chess.Board(game.current_fen)
    turn_color = "white" if board.turn == chess.WHITE else "black"
    if turn_color != game.ai_color:
        return None

    move, engine_label = choose_ai_move(board, game.ai_difficulty or ChessGame.Difficulty.MEDIUM)
    game, chess_move = submit_move(game_id=game.pk, uci=move.uci(), is_ai_move=True)
    if game.engine_used != engine_label:
        ChessGame.objects.filter(pk=game.pk).update(engine_used=engine_label)
    return chess_move


def claim_timeout(game_id: Any, user: Optional[User] = None) -> ChessGame:
    """Verify server-side clock expiration and finalize the game on timeout."""
    with transaction.atomic():
        game = ChessGame.objects.select_for_update().get(pk=game_id)
        if game.status != ChessGame.Status.ACTIVE:
            raise ValueError("Game is already finished.")
        if game.time_control_seconds <= 0 or game.last_move_at is None or not game.moves.exists():
            raise ValueError("Clock has not started or game is untimed.")

        if game.game_mode == ChessGame.GameMode.ONLINE:
            if not user or user not in (game.white_player, game.black_player):
                raise PermissionError("Only game participants can claim a timeout.")

        now = timezone.now()
        elapsed = max(0.0, (now - game.last_move_at).total_seconds())
        if game.turn == "white":
            remaining = game.white_time_remaining - elapsed
            if remaining > 0.5:
                raise ValueError("White still has time remaining.")
            game.white_time_remaining = 0.0
            _finalize_game_locked(game, "0-1", "timeout", "black")
        else:
            remaining = game.black_time_remaining - elapsed
            if remaining > 0.5:
                raise ValueError("Black still has time remaining.")
            game.black_time_remaining = 0.0
            _finalize_game_locked(game, "1-0", "timeout", "white")
        return game


def resign_game(game_id: Any, user: Optional[User] = None, color: str = "") -> ChessGame:
    with transaction.atomic():
        game = ChessGame.objects.select_for_update().get(pk=game_id)
        if game.status != ChessGame.Status.ACTIVE:
            raise ValueError("Game is already finished.")

        if game.game_mode == ChessGame.GameMode.ONLINE:
            if not user or not user.is_authenticated:
                raise PermissionError("Authentication required.")
            if user == game.white_player:
                resigning_color = "white"
            elif user == game.black_player:
                resigning_color = "black"
            else:
                raise PermissionError("You are not a player in this game.")
        elif game.game_mode == ChessGame.GameMode.AI:
            if game.created_by and user != game.created_by:
                raise PermissionError("Not authorized.")
            resigning_color = "black" if game.ai_color == "white" else "white"
        else:
            if game.created_by and user and user.is_authenticated and user != game.created_by:
                raise PermissionError("Not authorized.")
            resigning_color = color if color in ("white", "black") else game.turn

        winner_color = "black" if resigning_color == "white" else "white"
        result = "0-1" if winner_color == "black" else "1-0"
        _finalize_game_locked(game, result, "resignation", winner_color)
        return game


def offer_draw(game_id: Any, user: Optional[User] = None, color: str = "") -> ChessGame:
    with transaction.atomic():
        game = ChessGame.objects.select_for_update().get(pk=game_id)
        if game.status != ChessGame.Status.ACTIVE:
            raise ValueError("Game is not active.")

        if game.game_mode == ChessGame.GameMode.ONLINE:
            if not user or not user.is_authenticated:
                raise PermissionError("Authentication required.")
            if user == game.white_player:
                offering_color = "white"
            elif user == game.black_player:
                offering_color = "black"
            else:
                raise PermissionError("You are not a player in this game.")
        elif game.game_mode == ChessGame.GameMode.LOCAL:
            offering_color = color if color in ("white", "black") else game.turn
        else:
            raise ValueError("Draw offers are not supported against AI; you can restart or resign.")

        game.draw_offered_by = offering_color
        game.save(update_fields=["draw_offered_by"])
        return game


def respond_draw(game_id: Any, accept: bool, user: Optional[User] = None) -> ChessGame:
    with transaction.atomic():
        game = ChessGame.objects.select_for_update().get(pk=game_id)
        if game.status != ChessGame.Status.ACTIVE:
            raise ValueError("Game is not active.")
        if not game.draw_offered_by:
            raise ValueError("No draw offer is pending.")

        if game.game_mode == ChessGame.GameMode.ONLINE:
            if not user or not user.is_authenticated:
                raise PermissionError("Authentication required.")
            if user == game.white_player:
                responder_color = "white"
            elif user == game.black_player:
                responder_color = "black"
            else:
                raise PermissionError("You are not a player in this game.")
            if responder_color == game.draw_offered_by:
                raise ValueError("You cannot accept your own draw offer.")

        if accept:
            _finalize_game_locked(game, "1/2-1/2", "draw_agreement", "draw")
        else:
            game.draw_offered_by = ""
            game.save(update_fields=["draw_offered_by"])
        return game


def undo_last_move(game_id: Any, user: Optional[User] = None) -> ChessGame:
    with transaction.atomic():
        game = ChessGame.objects.select_for_update().get(pk=game_id)
        if game.game_mode == ChessGame.GameMode.ONLINE:
            raise ValueError("Undo is not permitted in online multiplayer matches.")
        if game.status != ChessGame.Status.ACTIVE:
            raise ValueError("Cannot undo moves in a completed game.")
        if game.created_by and user and user.is_authenticated and user != game.created_by:
            raise PermissionError("Not authorized.")

        moves = list(game.moves.order_by("ply_number"))
        if not moves:
            raise ValueError("No moves to undo.")

        if game.game_mode == ChessGame.GameMode.AI:
            # Pop AI move + human move so it returns to human turn
            human_color = "black" if game.ai_color == "white" else "white"
            if moves[-1].player_color != human_color and len(moves) >= 2:
                to_delete = [moves[-1].pk, moves[-2].pk]
            elif moves[-1].player_color == human_color:
                to_delete = [moves[-1].pk]
            else:
                raise ValueError("Cannot undo initial AI opening move alone.")
            ChessMove.objects.filter(pk__in=to_delete).delete()
        else:
            moves[-1].delete()

        remaining = list(game.moves.order_by("ply_number"))
        if remaining:
            last_move = remaining[-1]
            game.current_fen = last_move.fen_after
        else:
            game.current_fen = STARTING_FEN

        board = chess.Board(game.current_fen)
        game.turn = "white" if board.turn == chess.WHITE else "black"
        game.draw_offered_by = ""
        game.pgn_text = _build_pgn(game)
        game.save()
        return game


def get_game_state_payload(game: ChessGame) -> dict[str, Any]:
    """Serialize full authoritative game state for REST API & WebSockets."""
    board = chess.Board(game.current_fen)
    captured_w, captured_b, material_adv = _compute_captured_pieces(board)
    moves_qs = game.moves.order_by("ply_number")
    moves_list = [
        {
            "ply_number": m.ply_number,
            "move_number": m.move_number,
            "player_color": m.player_color,
            "from_square": m.from_square,
            "to_square": m.to_square,
            "promotion": m.promotion,
            "uci": m.uci,
            "san": m.san,
            "is_capture": m.is_capture,
            "is_check": m.is_check,
            "is_checkmate": m.is_checkmate,
        }
        for m in moves_qs
    ]

    check_square = ""
    if board.is_check():
        king_sq = board.king(board.turn)
        if king_sq is not None:
            check_square = chess.square_name(king_sq)

    last_move = None
    if moves_list:
        lm = moves_list[-1]
        last_move = {"from_square": lm["from_square"], "to_square": lm["to_square"], "san": lm["san"]}

    return {
        "id": str(game.id),
        "game_mode": game.game_mode,
        "ai_difficulty": game.ai_difficulty,
        "ai_color": game.ai_color,
        "engine_used": game.engine_used,
        "is_rated": game.is_rated,
        "white_player": game.white_player.username if game.white_player else None,
        "black_player": game.black_player.username if game.black_player else None,
        "fen": game.current_fen,
        "pgn": game.pgn_text,
        "turn": "white" if board.turn == chess.WHITE else "black",
        "status": game.status,
        "result": game.result,
        "termination_reason": game.termination_reason,
        "winner": game.winner.username if game.winner else None,
        "winner_color": game.winner_color,
        "draw_offered_by": game.draw_offered_by,
        "in_check": board.is_check(),
        "check_square": check_square,
        "legal_moves": get_legal_moves_map(board) if game.status == ChessGame.Status.ACTIVE else {},
        "captured_by_white": captured_w,
        "captured_by_black": captured_b,
        "material_advantage": material_adv,
        "last_move": last_move,
        "moves": moves_list,
        "time_control_seconds": game.time_control_seconds,
        "increment_seconds": game.increment_seconds,
        "white_time_remaining": round(game.white_time_remaining, 1),
        "black_time_remaining": round(game.black_time_remaining, 1),
        "start_time": game.start_time.isoformat() if game.start_time else None,
        "end_time": game.end_time.isoformat() if game.end_time else None,
    }
