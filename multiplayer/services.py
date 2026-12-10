import logging
import random
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from chess_game.models import ChessGame
from chess_game.services import resign_game

from .models import ChessRoom, GameInvitation

User = get_user_model()
logger = logging.getLogger(__name__)

CLEANUP_CACHE_KEY = "multiplayer:room_cleanup_last_run"


def get_room_expiration_cutoff():
    minutes = max(1, int(getattr(settings, "ROOM_EXPIRATION_MINUTES", 30)))
    return timezone.now() - timedelta(minutes=minutes)


def is_room_expired(room: ChessRoom) -> bool:
    """Only waiting rooms without a guest can expire; active games never expire."""
    if room.status != ChessRoom.Status.WAITING or room.guest_id is not None:
        return False
    return room.created_at <= get_room_expiration_cutoff()


def _close_waiting_rooms_queryset(rooms_qs, reason: str) -> int:
    """
    Atomically close eligible waiting rooms, abandon their waiting ChessGame records,
    and expire pending invitations. Completed games and history are never touched.
    """
    locked_rooms = list(
        rooms_qs.select_for_update(of=("self",), skip_locked=True).values_list("id", "game_id")
    )
    if not locked_rooms:
        return 0

    room_ids = [r[0] for r in locked_rooms]
    game_ids = [r[1] for r in locked_rooms if r[1] is not None]
    now = timezone.now()

    updated = ChessRoom.objects.filter(
        id__in=room_ids, status=ChessRoom.Status.WAITING, guest__isnull=True
    ).update(status=ChessRoom.Status.CLOSED, updated_at=now)

    if game_ids:
        ChessGame.objects.filter(
            id__in=game_ids, status=ChessGame.Status.WAITING
        ).update(
            status=ChessGame.Status.ABANDONED,
            termination_reason=reason,
            end_time=now,
        )

    GameInvitation.objects.filter(
        room_id__in=room_ids, status=GameInvitation.Status.PENDING
    ).update(status=GameInvitation.Status.EXPIRED, responded_at=now)

    return updated


def expire_stale_rooms(force: bool = False) -> int:
    """
    Idempotently expire unused waiting rooms older than ROOM_EXPIRATION_MINUTES.
    Throttled via cache so normal lobby requests do not scan on every hit.
    """
    throttle_secs = max(0, int(getattr(settings, "ROOM_CLEANUP_THROTTLE_SECONDS", 60)))
    if not force and throttle_secs > 0:
        try:
            if cache.get(CLEANUP_CACHE_KEY):
                return 0
            cache.set(CLEANUP_CACHE_KEY, 1, timeout=throttle_secs)
        except Exception as exc:
            logger.warning("Cleanup throttle cache unavailable (%s): %s", type(exc).__name__, exc)

    cutoff = get_room_expiration_cutoff()
    with transaction.atomic():
        stale_qs = ChessRoom.objects.filter(
            status=ChessRoom.Status.WAITING,
            guest__isnull=True,
            created_at__lte=cutoff,
        )
        expired_count = _close_waiting_rooms_queryset(stale_qs, reason="expired")

        # Also clean up orphan pending invitations pointing to closed/finished/playing rooms
        GameInvitation.objects.filter(
            status=GameInvitation.Status.PENDING,
            room__status__in=[ChessRoom.Status.CLOSED, ChessRoom.Status.FINISHED],
        ).update(status=GameInvitation.Status.EXPIRED, responded_at=timezone.now())

    return expired_count


def get_user_active_rooms(user: User):
    return (
        ChessRoom.objects.filter(
            Q(host=user) | Q(guest=user),
            status__in=[ChessRoom.Status.WAITING, ChessRoom.Status.PLAYING],
        )
        .filter(
            Q(game__isnull=True)
            | Q(game__status__in=[ChessGame.Status.WAITING, ChessGame.Status.ACTIVE])
        )
        .select_related("host", "guest", "game")
        .order_by("-created_at")
    )


def get_open_public_challenges(user: User):
    cutoff = get_room_expiration_cutoff()
    return (
        ChessRoom.objects.filter(
            status=ChessRoom.Status.WAITING,
            is_public=True,
            guest__isnull=True,
            created_at__gt=cutoff,
        )
        .filter(Q(game__isnull=True) | Q(game__status=ChessGame.Status.WAITING))
        .exclude(host=user)
        .select_related("host", "host__stats", "game")
        .order_by("-created_at")
    )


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
    expired_flag = False
    with transaction.atomic():
        # Use of=("self",) so PostgreSQL locks only ChessRoom and not nullable outer-joined tables
        room = (
            ChessRoom.objects.select_for_update(of=("self",))
            .select_related("game", "host", "guest")
            .get(room_code=code)
        )

        if is_room_expired(room):
            _close_waiting_rooms_queryset(
                ChessRoom.objects.filter(pk=room.pk), reason="expired"
            )
            expired_flag = True
        else:
            # Idempotent rejoin for host or guest
            if user in (room.host, room.guest):
                return room

            if room.status != ChessRoom.Status.WAITING or room.guest is not None:
                raise ValueError("This room is already full, cancelled, or closed.")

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
                room.game = game

            GameInvitation.objects.filter(
                room=room, status=GameInvitation.Status.PENDING
            ).update(status=GameInvitation.Status.ACCEPTED, responded_at=timezone.now())

    if expired_flag:
        raise ValueError("This room has expired and can no longer be joined.")

    return room


def cancel_room(room_code: str, user: User) -> ChessRoom:
    """
    Cancel an unused waiting room owned by `user`.
    Active matches and rooms owned by other users cannot be cancelled here.
    """
    code = room_code.strip().upper()
    with transaction.atomic():
        room = (
            ChessRoom.objects.select_for_update(of=("self",))
            .select_related("game", "host", "guest")
            .get(room_code=code)
        )
        if room.host_id != user.id:
            raise PermissionError("Only the room owner can cancel this room.")

        if room.status == ChessRoom.Status.PLAYING or room.guest_id is not None:
            raise ValueError("Active matches cannot be cancelled. Use Resign or Leave instead.")

        if room.status == ChessRoom.Status.FINISHED:
            raise ValueError("Completed matches cannot be cancelled.")

        if room.status == ChessRoom.Status.CLOSED:
            return room

        now = timezone.now()
        room.status = ChessRoom.Status.CLOSED
        room.save(update_fields=["status", "updated_at"])

        if room.game_id:
            ChessGame.objects.select_for_update().filter(
                pk=room.game_id, status=ChessGame.Status.WAITING
            ).update(
                status=ChessGame.Status.ABANDONED,
                termination_reason="cancelled",
                end_time=now,
            )

        GameInvitation.objects.filter(
            room=room, status=GameInvitation.Status.PENDING
        ).update(status=GameInvitation.Status.EXPIRED, responded_at=now)

        room.refresh_from_db()
    return room


def clear_old_rooms(user: User, min_age_minutes: int | None = None) -> int:
    """
    Clear all eligible waiting rooms owned by `user` where no opponent has joined.
    Never touches active games, completed games, or rooms owned by other users.
    """
    if min_age_minutes is None:
        min_age_minutes = int(getattr(settings, "ROOM_CLEAR_OLD_MINUTES", 0))

    with transaction.atomic():
        qs = ChessRoom.objects.filter(
            host=user,
            status=ChessRoom.Status.WAITING,
            guest__isnull=True,
        )
        if min_age_minutes > 0:
            cutoff = timezone.now() - timedelta(minutes=min_age_minutes)
            qs = qs.filter(created_at__lte=cutoff)

        return _close_waiting_rooms_queryset(qs, reason="cancelled")


def leave_room(room_code: str, user: User) -> ChessRoom:
    code = room_code.strip().upper()
    with transaction.atomic():
        room = (
            ChessRoom.objects.select_for_update(of=("self",))
            .select_related("game", "host", "guest")
            .get(room_code=code)
        )
        if user not in (room.host, room.guest):
            raise PermissionError("You are not a participant in this room.")

        if room.status == ChessRoom.Status.WAITING:
            if user == room.host:
                now = timezone.now()
                room.status = ChessRoom.Status.CLOSED
                room.save(update_fields=["status", "updated_at"])
                if room.game_id:
                    ChessGame.objects.select_for_update().filter(
                        pk=room.game_id, status=ChessGame.Status.WAITING
                    ).update(
                        status=ChessGame.Status.ABANDONED,
                        termination_reason="abandoned",
                        end_time=now,
                    )
                GameInvitation.objects.filter(
                    room=room, status=GameInvitation.Status.PENDING
                ).update(status=GameInvitation.Status.EXPIRED, responded_at=now)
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
    Join an existing valid waiting public room hosted by another user, or create a new one.
    Returns (room, joined_existing).
    """
    expire_stale_rooms()
    cutoff = get_room_expiration_cutoff()
    with transaction.atomic():
        candidate = (
            ChessRoom.objects.select_for_update(of=("self",), skip_locked=True)
            .filter(
                status=ChessRoom.Status.WAITING,
                is_public=True,
                guest__isnull=True,
                created_at__gt=cutoff,
            )
            .filter(Q(game__isnull=True) | Q(game__status=ChessGame.Status.WAITING))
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
