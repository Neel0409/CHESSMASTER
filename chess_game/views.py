import random

from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, render
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .models import ChessGame
from .serializers import ChessMoveSerializer, CreateGameSerializer, SubmitMoveSerializer
from .services import (
    claim_timeout,
    execute_ai_turn,
    get_engine_status,
    get_game_state_payload,
    offer_draw,
    resign_game,
    submit_move,
    undo_last_move,
)


def _user_can_access_game(request, game: ChessGame) -> bool:
    if game.game_mode == ChessGame.GameMode.ONLINE:
        if not request.user.is_authenticated:
            return False
        return request.user in (game.white_player, game.black_player)
    if request.user.is_authenticated:
        if game.created_by is None or game.created_by == request.user:
            return True
        return request.user in (game.white_player, game.black_player)
    guest_ids = request.session.get("guest_game_ids", [])
    return str(game.id) in guest_ids


# -------------------- Web Page Views --------------------


def play_local_view(request):
    game_id = request.GET.get("game")
    initial_game = None
    if game_id:
        initial_game = ChessGame.objects.filter(
            pk=game_id, game_mode=ChessGame.GameMode.LOCAL
        ).first()
    return render(
        request,
        "chess/play_local.html",
        {
            "initial_game_id": str(initial_game.id) if initial_game else "",
        },
    )


def play_ai_view(request):
    engine_status = get_engine_status()
    game_id = request.GET.get("game")
    initial_game = None
    if game_id:
        initial_game = ChessGame.objects.filter(
            pk=game_id, game_mode=ChessGame.GameMode.AI
        ).first()
    return render(
        request,
        "chess/play_ai.html",
        {
            "engine_status": engine_status,
            "initial_game_id": str(initial_game.id) if initial_game else "",
        },
    )


def game_detail_view(request, game_id):
    game = get_object_or_404(
        ChessGame.objects.select_related("white_player", "black_player", "winner"),
        pk=game_id,
    )
    if (
        game.status != ChessGame.Status.COMPLETED
        and game.game_mode == ChessGame.GameMode.ONLINE
        and not _user_can_access_game(request, game)
    ):
        room = getattr(game, "room", None)
        if not (room and room.allow_spectators and request.user.is_authenticated):
            return HttpResponseForbidden("You do not have permission to view this active match.")
    payload = get_game_state_payload(game)
    return render(
        request,
        "chess/game_detail.html",
        {
            "game": game,
            "game_payload": payload,
        },
    )


# -------------------- REST API Views --------------------


class EngineStatusAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        return Response(get_engine_status(), status=status.HTTP_200_OK)


class GameListCreateAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        if request.user.is_authenticated:
            qs = ChessGame.objects.filter(
                Q(created_by=request.user)
                | Q(white_player=request.user)
                | Q(black_player=request.user)
            ).order_by("-start_time")[:30]
        else:
            guest_ids = request.session.get("guest_game_ids", [])
            qs = ChessGame.objects.filter(id__in=guest_ids).order_by("-start_time")[:20]

        games_data = [
            {
                "id": str(g.id),
                "game_mode": g.game_mode,
                "status": g.status,
                "result": g.result,
                "termination_reason": g.termination_reason,
                "white_player": g.white_player.username if g.white_player else None,
                "black_player": g.black_player.username if g.black_player else None,
                "ai_difficulty": g.ai_difficulty,
                "start_time": g.start_time.isoformat(),
            }
            for g in qs
        ]
        return Response({"games": games_data}, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = CreateGameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        mode = data["game_mode"]
        user = request.user if request.user.is_authenticated else None
        time_ctrl = data["time_control_seconds"]
        inc = data["increment_seconds"]

        kwargs = {
            "created_by": user,
            "game_mode": mode,
            "status": ChessGame.Status.ACTIVE,
            "time_control_seconds": time_ctrl,
            "increment_seconds": inc,
            "white_time_remaining": float(time_ctrl),
            "black_time_remaining": float(time_ctrl),
        }

        if mode == ChessGame.GameMode.LOCAL:
            kwargs["white_player"] = user
            kwargs["black_player"] = None
        elif mode == ChessGame.GameMode.AI:
            chosen = data["player_color"]
            if chosen == "random":
                chosen = random.choice(["white", "black"])
            ai_color = "black" if chosen == "white" else "white"
            kwargs["ai_difficulty"] = data["ai_difficulty"]
            kwargs["ai_color"] = ai_color
            kwargs["white_player"] = user if chosen == "white" else None
            kwargs["black_player"] = user if chosen == "black" else None
            engine_info = get_engine_status()
            kwargs["engine_used"] = engine_info["engine_name"]

        game = ChessGame.objects.create(**kwargs)

        if user is None:
            guest_ids = list(request.session.get("guest_game_ids", []))
            guest_ids.append(str(game.id))
            request.session["guest_game_ids"] = guest_ids[-20:]
            request.session.modified = True

        return Response(get_game_state_payload(game), status=status.HTTP_201_CREATED)


class GameDetailAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request, game_id):
        game = get_object_or_404(ChessGame, pk=game_id)
        if game.status != ChessGame.Status.COMPLETED and not _user_can_access_game(request, game):
            # Allow read-only view for room spectators if online game
            if not (game.game_mode == ChessGame.GameMode.ONLINE and request.user.is_authenticated):
                return Response(
                    {"detail": "You do not have permission to view this active game."},
                    status=status.HTTP_403_FORBIDDEN,
                )
        return Response(get_game_state_payload(game), status=status.HTTP_200_OK)


class GameMoveAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request, game_id):
        game = get_object_or_404(ChessGame, pk=game_id)
        if not _user_can_access_game(request, game):
            return Response(
                {"detail": "You are not authorized to make moves in this game."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = SubmitMoveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data

        try:
            updated_game, move = submit_move(
                game_id=game.pk,
                user=request.user if request.user.is_authenticated else None,
                uci=v.get("uci", ""),
                from_square=v.get("from_square", ""),
                to_square=v.get("to_square", ""),
                promotion=v.get("promotion", ""),
            )
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        payload = get_game_state_payload(updated_game)
        payload["last_played_move"] = ChessMoveSerializer(move).data if move else None
        return Response(payload, status=status.HTTP_200_OK)


class GameAIMoveAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai_move"

    def post(self, request, game_id):
        game = get_object_or_404(ChessGame, pk=game_id)
        if game.game_mode != ChessGame.GameMode.AI:
            return Response(
                {"detail": "Not an AI game."}, status=status.HTTP_400_BAD_REQUEST
            )
        if not _user_can_access_game(request, game):
            return Response(
                {"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN
            )

        try:
            ai_move = execute_ai_turn(game.pk)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        game.refresh_from_db()
        payload = get_game_state_payload(game)
        payload["ai_move"] = ChessMoveSerializer(ai_move).data if ai_move else None
        return Response(payload, status=status.HTTP_200_OK)


class GameMovesHistoryAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def get(self, request, game_id):
        game = get_object_or_404(ChessGame, pk=game_id)
        moves = game.moves.order_by("ply_number")
        return Response(
            {
                "game_id": str(game.id),
                "pgn": game.pgn_text,
                "moves": ChessMoveSerializer(moves, many=True).data,
            },
            status=status.HTTP_200_OK,
        )


class GameUndoAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request, game_id):
        game = get_object_or_404(ChessGame, pk=game_id)
        if not _user_can_access_game(request, game):
            return Response({"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN)
        try:
            updated = undo_last_move(
                game.pk, user=request.user if request.user.is_authenticated else None
            )
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(get_game_state_payload(updated), status=status.HTTP_200_OK)


class GameTimeoutAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "timeout"

    def post(self, request, game_id):
        game = get_object_or_404(ChessGame, pk=game_id)
        if not _user_can_access_game(request, game):
            return Response({"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN)
        try:
            updated = claim_timeout(
                game.pk,
                user=request.user if request.user.is_authenticated else None,
            )
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(get_game_state_payload(updated), status=status.HTTP_200_OK)


class GameResignAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request, game_id):
        game = get_object_or_404(ChessGame, pk=game_id)
        if not _user_can_access_game(request, game):
            return Response({"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN)
        color = request.data.get("color", "")
        try:
            updated = resign_game(
                game.pk,
                user=request.user if request.user.is_authenticated else None,
                color=color,
            )
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(get_game_state_payload(updated), status=status.HTTP_200_OK)


class GameTimeoutAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "timeout"

    def post(self, request, game_id):
        game = get_object_or_404(ChessGame, pk=game_id)
        if not _user_can_access_game(request, game):
            return Response({"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN)
        try:
            updated = claim_timeout(
                game.pk,
                user=request.user if request.user.is_authenticated else None,
            )
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(get_game_state_payload(updated), status=status.HTTP_200_OK)


class GameDrawOfferAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request, game_id):
        game = get_object_or_404(ChessGame, pk=game_id)
        if not _user_can_access_game(request, game):
            return Response({"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN)
        color = request.data.get("color", "")
        try:
            updated = offer_draw(
                game.pk,
                user=request.user if request.user.is_authenticated else None,
                color=color,
            )
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(get_game_state_payload(updated), status=status.HTTP_200_OK)


class GameTimeoutAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "timeout"

    def post(self, request, game_id):
        game = get_object_or_404(ChessGame, pk=game_id)
        if not _user_can_access_game(request, game):
            return Response({"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN)
        try:
            updated = claim_timeout(
                game.pk,
                user=request.user if request.user.is_authenticated else None,
            )
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(get_game_state_payload(updated), status=status.HTTP_200_OK)


class GameDrawAcceptAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request, game_id):
        game = get_object_or_404(ChessGame, pk=game_id)
        if not _user_can_access_game(request, game):
            return Response({"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN)
        accept = request.data.get("accept", True)
        if isinstance(accept, str):
            accept = accept.lower() in ("true", "1", "yes")
        try:
            from .services import respond_draw

            updated = respond_draw(
                game.pk,
                accept=bool(accept),
                user=request.user if request.user.is_authenticated else None,
            )
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(get_game_state_payload(updated), status=status.HTTP_200_OK)


class GameTimeoutAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "timeout"

    def post(self, request, game_id):
        game = get_object_or_404(ChessGame, pk=game_id)
        if not _user_can_access_game(request, game):
            return Response({"detail": "Not authorized."}, status=status.HTTP_403_FORBIDDEN)
        try:
            updated = claim_timeout(
                game.pk,
                user=request.user if request.user.is_authenticated else None,
            )
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(get_game_state_payload(updated), status=status.HTTP_200_OK)
