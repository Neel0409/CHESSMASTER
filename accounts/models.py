from django.conf import settings
from django.db import models


class UserProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    avatar = models.ImageField(upload_to="avatars/", null=True, blank=True)
    bio = models.TextField(max_length=300, blank=True, default="")
    country = models.CharField(max_length=60, blank=True, default="")
    is_online = models.BooleanField(default=False)
    last_seen = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.username} Profile"

    @property
    def avatar_url(self):
        if self.avatar and self.avatar.name:
            try:
                if self.avatar.storage.exists(self.avatar.name):
                    return self.avatar.url
            except Exception:
                return ""
        return ""


class PlayerStatistics(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="stats",
    )
    rating = models.IntegerField(default=1200, db_index=True)
    best_rating = models.IntegerField(default=1200)
    total_games = models.PositiveIntegerField(default=0)
    wins = models.PositiveIntegerField(default=0, db_index=True)
    losses = models.PositiveIntegerField(default=0)
    draws = models.PositiveIntegerField(default=0)
    ai_games = models.PositiveIntegerField(default=0)
    ai_wins = models.PositiveIntegerField(default=0)
    online_games = models.PositiveIntegerField(default=0)
    online_wins = models.PositiveIntegerField(default=0)
    current_streak = models.IntegerField(default=0)
    best_streak = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Player statistics"
        ordering = ["-rating", "-wins"]

    def __str__(self):
        return f"{self.user.username} ({self.rating} ELO)"

    @property
    def win_percentage(self):
        if self.total_games == 0:
            return 0.0
        return round((self.wins / self.total_games) * 100, 1)


class RatingHistory(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="rating_history",
    )
    game = models.ForeignKey(
        "chess_game.ChessGame",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="rating_changes",
    )
    rating_before = models.IntegerField()
    rating_after = models.IntegerField()
    delta = models.IntegerField()
    recorded_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name_plural = "Rating histories"
        ordering = ["-recorded_at"]

    def __str__(self):
        sign = "+" if self.delta >= 0 else ""
        return f"{self.user.username}: {self.rating_before} -> {self.rating_after} ({sign}{self.delta})"
