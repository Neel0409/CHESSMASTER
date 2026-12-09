import uuid

from django.conf import settings
from django.db import models

STARTING_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class ChessGame(models.Model):
    class GameMode(models.TextChoices):
        LOCAL = "local", "Local (Same Device)"
        AI = "ai", "Vs Computer"
        ONLINE = "online", "Online Multiplayer"

    class Difficulty(models.TextChoices):
        EASY = "easy", "Easy"
        MEDIUM = "medium", "Medium"
        HARD = "hard", "Hard"

    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting"
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        ABANDONED = "abandoned", "Abandoned"

    class Result(models.TextChoices):
        ONGOING = "*", "Ongoing"
        WHITE_WIN = "1-0", "White Wins"
        BLACK_WIN = "0-1", "Black Wins"
        DRAW = "1/2-1/2", "Draw"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    white_player = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="white_games",
    )
    black_player = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="black_games",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_games",
    )
    game_mode = models.CharField(
        max_length=16, choices=GameMode.choices, default=GameMode.LOCAL, db_index=True
    )
    ai_difficulty = models.CharField(
        max_length=16, choices=Difficulty.choices, blank=True, default=""
    )
    ai_color = models.CharField(max_length=10, blank=True, default="")
    engine_used = models.CharField(max_length=64, blank=True, default="")
    is_rated = models.BooleanField(default=False)

    current_fen = models.CharField(max_length=120, default=STARTING_FEN)
    pgn_text = models.TextField(blank=True, default="")
    turn = models.CharField(max_length=5, default="white")

    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.ACTIVE, db_index=True
    )
    result = models.CharField(
        max_length=10, choices=Result.choices, default=Result.ONGOING
    )
    termination_reason = models.CharField(max_length=64, blank=True, default="")
    winner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="won_games",
    )
    winner_color = models.CharField(max_length=10, blank=True, default="")
    draw_offered_by = models.CharField(max_length=10, blank=True, default="")

    time_control_seconds = models.PositiveIntegerField(default=600)
    increment_seconds = models.PositiveIntegerField(default=0)
    white_time_remaining = models.FloatField(default=600.0)
    black_time_remaining = models.FloatField(default=600.0)
    last_move_at = models.DateTimeField(null=True, blank=True)

    stats_applied = models.BooleanField(default=False)
    start_time = models.DateTimeField(auto_now_add=True, db_index=True)
    end_time = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-start_time"]
        indexes = [
            models.Index(fields=["status", "game_mode"]),
            models.Index(fields=["white_player", "status"]),
            models.Index(fields=["black_player", "status"]),
        ]

    def __str__(self):
        w = self.white_player.username if self.white_player else ("AI" if self.ai_color == "white" else "Player 1")
        b = self.black_player.username if self.black_player else ("AI" if self.ai_color == "black" else "Player 2")
        return f"{self.get_game_mode_display()}: {w} vs {b} [{self.result}]"


class ChessMove(models.Model):
    game = models.ForeignKey(
        ChessGame, on_delete=models.CASCADE, related_name="moves"
    )
    ply_number = models.PositiveIntegerField()
    move_number = models.PositiveIntegerField()
    player_color = models.CharField(
        max_length=5, choices=[("white", "White"), ("black", "Black")]
    )
    played_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="played_moves",
    )
    from_square = models.CharField(max_length=2)
    to_square = models.CharField(max_length=2)
    promotion = models.CharField(max_length=1, blank=True, default="")
    uci = models.CharField(max_length=5)
    san = models.CharField(max_length=16)
    fen_after = models.CharField(max_length=120)
    is_capture = models.BooleanField(default=False)
    is_check = models.BooleanField(default=False)
    is_checkmate = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ply_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["game", "ply_number"], name="unique_game_ply"
            )
        ]

    def __str__(self):
        return f"{self.game_id} #{self.ply_number}: {self.san}"
