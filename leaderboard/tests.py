from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import RatingHistory
from chess_game.models import ChessGame
from chess_game.services import apply_game_outcome_stats, resign_game, submit_move

User = get_user_model()


class LeaderboardAndStatisticsTests(TestCase):
    def setUp(self):
        self.u1 = User.objects.create_user("grandmaster", "gm@example.com", "StrongPass123!")
        self.u2 = User.objects.create_user("challenger", "ch@example.com", "StrongPass123!")
        self.api_client = APIClient()

    def test_statistics_and_elo_update_only_for_completed_games(self):
        # Unfinished game should not affect stats
        unfinished = ChessGame.objects.create(
            white_player=self.u1,
            black_player=self.u2,
            game_mode=ChessGame.GameMode.ONLINE,
            is_rated=True,
            status=ChessGame.Status.ACTIVE,
        )
        apply_game_outcome_stats(unfinished)
        self.u1.stats.refresh_from_db()
        self.assertEqual(self.u1.stats.total_games, 0)
        self.assertEqual(self.u1.stats.rating, 1200)

        # Complete game via resignation
        submit_move(unfinished.pk, user=self.u1, uci="e2e4")
        resign_game(unfinished.pk, user=self.u2)

        self.u1.stats.refresh_from_db()
        self.u2.stats.refresh_from_db()
        self.assertEqual(self.u1.stats.total_games, 1)
        self.assertEqual(self.u1.stats.wins, 1)
        self.assertEqual(self.u1.stats.win_percentage, 100.0)
        self.assertGreater(self.u1.stats.rating, 1200)
        self.assertEqual(self.u2.stats.losses, 1)
        self.assertLess(self.u2.stats.rating, 1200)
        self.assertEqual(RatingHistory.objects.count(), 2)

    def test_leaderboard_api_sorting_search_and_rank(self):
        self.u1.stats.rating = 1520
        self.u1.stats.wins = 10
        self.u1.stats.total_games = 12
        self.u1.stats.save()

        self.u2.stats.rating = 1310
        self.u2.stats.wins = 15
        self.u2.stats.total_games = 20
        self.u2.stats.save()

        by_rating = self.api_client.get("/api/leaderboard/?sort=rating")
        self.assertEqual(by_rating.status_code, status.HTTP_200_OK)
        self.assertEqual(by_rating.data["results"][0]["username"], "grandmaster")
        self.assertEqual(by_rating.data["results"][0]["rank"], 1)

        by_wins = self.api_client.get("/api/leaderboard/?sort=wins")
        self.assertEqual(by_wins.status_code, status.HTTP_200_OK)
        self.assertEqual(by_wins.data["results"][0]["username"], "challenger")

        search_resp = self.api_client.get("/api/leaderboard/?q=grand")
        self.assertEqual(search_resp.data["count"], 1)

        rank_resp = self.api_client.get("/api/leaderboard/rank/challenger/")
        self.assertEqual(rank_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(rank_resp.data["rank"], 2)

    def test_public_pages_render_cleanly(self):
        for name in ("home", "chess_game:play_local", "chess_game:play_ai", "leaderboard:index"):
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 200)
