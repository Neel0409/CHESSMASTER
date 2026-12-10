import random
from typing import Optional

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from chess_game.models import ChessGame
from chess_game.services import resign_game

from .models import ChessRoom, GameInvitation

User = get_user_model()


def create_room(
    host: User,
    host_color: str = "white",
    is_public: bool = False,
    is_rated: bool = True,
    allow_spectators: bool = False,
    time_control_seconds: int = 600,
    increment_seconds: int = 5,
) -> ChessRoom:
    if host_color == "random":
        host_color = random.choice(["white", "black"])
    if host_color not in ("white", "black"):
        host_color = "white"

    with transaction.atomic():
        game = ChessGame.objects.create(
            created_by=host,
            white_player=host if host_color == "white" else None,
            black_player=host if host_color == "black" else None,
            game_mode=ChessGame.GameMode.ONLINE,
            is_rated=is_rated,
            status=ChessGame.Status.WAITING,
            time_control_seconds=time_control_seconds,
            increment_seconds=increment_seconds,
            white_time_remaining=float(time_control_seconds),
            black_time_remaining=float(time_control_seconds),
        )
        room = ChessRoom.objects.create(
            host=host,
            host_color=host_color,
            status=ChessRoom.Status.WAITING,
            is_public=is_public,
            is_rated=is_rated,
            allow_spectators=allow_spectators,
            time_control_seconds=time_control_seconds,
            increment_seconds=increment_seconds,
            game=game,
        )
        GameInvitation.objects.create(room=room, sender=host)
    return room


def join_room(room_code: str, user: User) -> ChessRoom:
    code = room_code.strip().upper()
    with transaction.atomic():
        # Use of=("self",) so PostgreSQL locks only ChessRoom and not nullable outer-joined tables
        room = (
            ChessRoom.objects.select_for_update(of=("self",))
            .select_related("game", "host", "guest")
            .get(room_code=code)
        )
        # Idempotent rejoin for host or guest
        if user in (room.host, room.guest):
            return room

        if room.status != ChessRoom.Status.WAITING or room.guest is not None:
            raise ValueError("This room is already full or closed.")

        room.guest = user
        room.status = ChessRoom.Status.PLAYING
        room.save(update_fields=["guest", "status", "updated_at"])

        if room.game_id:
            game = ChessGame.objects.select_for_update().get(pk=room.game_id)
            if room.host_color == "white":
                game.black_player = user
            else:
                game.white_player = user
            game.status = ChessGame.Status.ACTIVE
            game.last_move_at = timezone.now()
            game.save(update_fields=["white_player", "black_player", "status", "last_move_at"])
            # Keep cached relation on returned ChessRoom up to date for immediate serialization
            room.game = game

    return room


def leave_room(room_code: str, user: User) -> ChessRoom:
    code = room_code.strip().upper()
    with transaction.atomic():
        # Use of=("self",) so PostgreSQL does not fail with outer-join FOR UPDATE on nullable game/guest
        room = (
            ChessRoom.objects.select_for_update(of=("self",))
            .select_related("game", "host", "guest")
            .get(room_code=code)
        )
        if user not in (room.host, room.guest):
            raise PermissionError("You are not a participant in this room.")

        if room.status == ChessRoom.Status.WAITING:
            if user == room.host:
                room.status = ChessRoom.Status.CLOSED
                room.save(update_fields=["status", "updated_at"])
                if room.game_id:
                    ChessGame.objects.select_for_update().filter(pk=room.game_id).update(
                        status=ChessGame.Status.ABANDONED,
                        termination_reason="abandoned",
                        end_time=timezone.now(),
                    )
        elif room.status == ChessRoom.Status.PLAYING and room.game_id:
            if room.game.status == ChessGame.Status.ACTIVE:
                resign_game(room.game_id, user=user)
                room.refresh_from_db()
            elif room.game.status == ChessGame.Status.COMPLETED:
                room.status = ChessRoom.Status.FINISHED
                room.save(update_fields=["status", "updated_at"])

    return room


def find_or_create_matchmaking(
    user: User,
    time_control_seconds: int = 600,
    increment_seconds: int = 5,
    is_rated: bool = True,
) -> tuple[ChessRoom, bool]:
    """
    Join an existing waiting public room hosted by another user, or create a new one.
    Returns (room, joined_existing).
    """
    with transaction.atomic():
        candidate = (
            ChessRoom.objects.select_for_update(of=("self",), skip_locked=True)
            .filter(
                status=ChessRoom.Status.WAITING,
                is_public=True,
                guest__isnull=True,
            )
            .exclude(host=user)
            .order_by("created_at")
            .first()
        )
        if candidate:
            joined = join_room(candidate.room_code, user)
            return joined, True

    created = create_room(
        host=user,
        host_color="random",
        is_public=True,
        is_rated=is_rated,
        allow_spectators=True,
        time_control_seconds=time_control_seconds,
        increment_seconds=increment_seconds,
    )
    return created, False
