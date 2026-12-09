from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from chess_game.models import ChessGame
from chess_game.services import execute_ai_turn, submit_move

User = get_user_model()


class ChessGameEngineTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("player1", "p1@example.com", "StrongPass123!")
        self.other = User.objects.create_user("player2", "p2@example.com", "StrongPass123!")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_create_local_game_and_legal_move(self):
        resp = self.client.post("/api/games/", {"game_mode": "local"}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        game_id = resp.data["id"]

        move_resp = self.client.post(
            f"/api/games/{game_id}/move/",
            {"from_square": "e2", "to_square": "e4"},
            format="json",
        )
        self.assertEqual(move_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(move_resp.data["turn"], "black")
        self.assertEqual(len(move_resp.data["moves"]), 1)
        self.assertEqual(move_resp.data["moves"][0]["san"], "e4")

    def test_illegal_move_rejected(self):
        resp = self.client.post("/api/games/", {"game_mode": "local"}, format="json")
        game_id = resp.data["id"]

        # Pawn cannot jump 3 squares
        bad_resp = self.client.post(
            f"/api/games/{game_id}/move/",
            {"from_square": "e2", "to_square": "e5"},
            format="json",
        )
        self.assertEqual(bad_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(ChessGame.objects.get(pk=game_id).moves.count(), 0)

    def test_out_of_turn_move_rejected_in_online_game(self):
        game = ChessGame.objects.create(
            white_player=self.user,
            black_player=self.other,
            game_mode=ChessGame.GameMode.ONLINE,
            status=ChessGame.Status.ACTIVE,
        )
        # Black tries to move on White's turn
        with self.assertRaises(PermissionError):
            submit_move(game.pk, user=self.other, uci="e7e5")

        # White moves legally
        submit_move(game.pk, user=self.user, uci="e2e4")

        # White tries to move again on Black's turn
        with self.assertRaises(PermissionError):
            submit_move(game.pk, user=self.user, uci="d2d4")

    def test_checkmate_detection_fools_mate(self):
        resp = self.client.post("/api/games/", {"game_mode": "local"}, format="json")
        game_id = resp.data["id"]

        for uci in ("f2f3", "e7e5", "g2g4", "d8h4"):
            r = self.client.post(f"/api/games/{game_id}/move/", {"uci": uci}, format="json")
            self.assertEqual(r.status_code, status.HTTP_200_OK)

        final_resp = self.client.get(f"/api/games/{game_id}/")
        self.assertEqual(final_resp.data["status"], "completed")
        self.assertEqual(final_resp.data["result"], "0-1")
        self.assertEqual(final_resp.data["termination_reason"], "checkmate")
        self.assertEqual(final_resp.data["winner_color"], "black")

    def test_draw_detection_by_agreement_and_threefold_repetition(self):
        # 1. Draw agreement via API
        resp = self.client.post("/api/games/", {"game_mode": "local"}, format="json")
        game_id = resp.data["id"]
        self.client.post(f"/api/games/{game_id}/offer-draw/", {"color": "white"}, format="json")
        draw_resp = self.client.post(
            f"/api/games/{game_id}/accept-draw/", {"accept": True}, format="json"
        )
        self.assertEqual(draw_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(draw_resp.data["status"], "completed")
        self.assertEqual(draw_resp.data["result"], "1/2-1/2")
        self.assertEqual(draw_resp.data["termination_reason"], "draw_agreement")

        # 2. Threefold repetition automatic detection
        rep_game = self.client.post("/api/games/", {"game_mode": "local"}, format="json").data["id"]
        cycle = ("g1f3", "g8f6", "f3g1", "f6g8")
        for _ in range(2):
            for uci in cycle:
                self.client.post(f"/api/games/{rep_game}/move/", {"uci": uci}, format="json")
        rep_state = self.client.get(f"/api/games/{rep_game}/").data
        self.assertEqual(rep_state["status"], "completed")
        self.assertEqual(rep_state["result"], "1/2-1/2")
        self.assertEqual(rep_state["termination_reason"], "threefold_repetition")

    def test_ai_game_and_fallback_engine_move_plus_undo(self):
        resp = self.client.post(
            "/api/games/",
            {"game_mode": "ai", "ai_difficulty": "easy", "player_color": "white"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        game_id = resp.data["id"]

        self.client.post(f"/api/games/{game_id}/move/", {"uci": "e2e4"}, format="json")
        ai_resp = self.client.post(f"/api/games/{game_id}/ai-move/", format="json")
        self.assertEqual(ai_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(ai_resp.data["moves"]), 2)
        self.assertEqual(ai_resp.data["turn"], "white")

        # Undo should revert both AI and human move back to initial turn
        undo_resp = self.client.post(f"/api/games/{game_id}/undo/", format="json")
        self.assertEqual(undo_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(undo_resp.data["moves"]), 0)
        self.assertEqual(undo_resp.data["turn"], "white")

    def test_pawn_promotion_requires_choice_and_promotes(self):
        game = ChessGame.objects.create(
            created_by=self.user,
            game_mode=ChessGame.GameMode.LOCAL,
            current_fen="4k3/P7/8/8/8/8/8/4K3 w - - 0 1",
            status=ChessGame.Status.ACTIVE,
        )
        # Missing promotion piece rejected
        bad = self.client.post(
            f"/api/games/{game.id}/move/",
            {"from_square": "a7", "to_square": "a8"},
            format="json",
        )
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)

        good = self.client.post(
            f"/api/games/{game.id}/move/",
            {"from_square": "a7", "to_square": "a8", "promotion": "q"},
            format="json",
        )
        self.assertEqual(good.status_code, status.HTTP_200_OK)
        self.assertEqual(good.data["moves"][0]["san"], "a8=Q+")

    def test_timeout_finalization_commits_and_claim_timeout_works(self):
        from datetime import timedelta
        from django.utils import timezone

        game = ChessGame.objects.create(
            white_player=self.user,
            black_player=self.other,
            game_mode=ChessGame.GameMode.ONLINE,
            is_rated=True,
            status=ChessGame.Status.ACTIVE,
            time_control_seconds=60,
            white_time_remaining=60.0,
            black_time_remaining=5.0,
        )
        submit_move(game.pk, user=self.user, uci="e2e4")
        # Simulate black clock expiration
        ChessGame.objects.filter(pk=game.pk).update(
            last_move_at=timezone.now() - timedelta(seconds=10)
        )
        resp = self.client.post(f"/api/games/{game.id}/timeout/", format="json")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["status"], "completed")
        self.assertEqual(resp.data["termination_reason"], "timeout")
        self.assertEqual(resp.data["result"], "1-0")
