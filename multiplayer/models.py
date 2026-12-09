import secrets
import string
import uuid

from django.conf import settings
from django.db import models

from chess_game.models import ChessGame


def generate_room_code(length=8):
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def generate_invite_token():
    return secrets.token_urlsafe(16)


class ChessRoom(models.Model):
    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting for Opponent"
        PLAYING = "playing", "In Progress"
        FINISHED = "finished", "Finished"
        CLOSED = "closed", "Closed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room_code = models.CharField(
        max_length=12, unique=True, default=generate_room_code, db_index=True
    )
    host = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="hosted_rooms",
    )
    guest = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="joined_rooms",
    )
    host_color = models.CharField(
        max_length=5,
        choices=[("white", "White"), ("black", "Black")],
        default="white",
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.WAITING, db_index=True
    )
    is_public = models.BooleanField(default=False)
    is_rated = models.BooleanField(default=True)
    allow_spectators = models.BooleanField(default=False)
    time_control_seconds = models.PositiveIntegerField(default=600)
    increment_seconds = models.PositiveIntegerField(default=5)
    game = models.OneToOneField(
        ChessGame,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="room",
    )
    host_connected = models.BooleanField(default=False)
    guest_connected = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "is_public"]),
        ]

    def __str__(self):
        return f"Room {self.room_code} ({self.get_status_display()})"

    @property
    def white_user(self):
        return self.host if self.host_color == "white" else self.guest

    @property
    def black_user(self):
        return self.guest if self.host_color == "white" else self.host

    def save(self, *args, **kwargs):
        if not self.room_code:
            code = generate_room_code()
            while ChessRoom.objects.filter(room_code=code).exists():
                code = generate_room_code()
            self.room_code = code
        super().save(*args, **kwargs)


class GameInvitation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room = models.ForeignKey(
        ChessRoom, on_delete=models.CASCADE, related_name="invitations"
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_invitations",
    )
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="received_invitations",
    )
    invite_token = models.CharField(
        max_length=32, unique=True, default=generate_invite_token, db_index=True
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        target = self.recipient.username if self.recipient else "Link"
        return f"Invite {self.room.room_code} -> {target} ({self.status})"
