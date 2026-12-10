import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .models import ChessRoom, GameInvitation
from .serializers import ChessRoomSerializer, CreateRoomSerializer, JoinRoomSerializer
from .services import (
    _close_waiting_rooms_queryset,
    cancel_room,
    clear_old_rooms,
    create_room,
    expire_stale_rooms,
    find_or_create_matchmaking,
    get_open_public_challenges,
    get_user_active_rooms,
    is_room_expired,
    join_room,
    leave_room,
)

logger = logging.getLogger(__name__)


def _notify_room_group(room_code: str, event: str, actor: str) -> None:
    channel_layer = get_channel_layer()
    if channel_layer is not None:
        try:
            async_to_sync(channel_layer.group_send)(
                f"chess_room_{room_code}",
                {
                    "type": "broadcast_room_state",
                    "event": event,
                    "actor": actor,
                },
            )
        except Exception as exc:
            logger.warning(
                "Channel layer notification failed for room %s (%s): %s",
                room_code,
                type(exc).__name__,
                exc,
            )


def _can_view_room(user, room: ChessRoom) -> bool:
    if user in (room.host, room.guest):
        return True
    if room.allow_spectators:
        return True
    return False


def _serialize_lobby_room(room: ChessRoom, current_user) -> dict:
    host_rating = 1200
    if hasattr(room.host, "stats") and room.host.stats:
        host_rating = room.host.stats.rating
    return {
        "room_code": room.room_code,
        "status": room.status,
        "status_display": room.get_status_display(),
        "host": room.host.username,
        "guest": room.guest.username if room.guest else None,
        "host_rating": host_rating,
        "is_public": room.is_public,
        "is_rated": room.is_rated,
        "time_control_seconds": room.time_control_seconds,
        "increment_seconds": room.increment_seconds,
        "is_owner": room.host_id == current_user.id,
        "can_cancel": (
            room.host_id == current_user.id
            and room.status == ChessRoom.Status.WAITING
            and room.guest_id is None
        ),
        "created_at": room.created_at.isoformat(),
    }


# -------------------- Web Page Views --------------------


@login_required
def lobby_view(request):
    expire_stale_rooms()
    public_rooms = get_open_public_challenges(request.user)[:20]
    my_rooms = get_user_active_rooms(request.user)[:15]
    spectate_rooms = (
        ChessRoom.objects.filter(
            status=ChessRoom.Status.PLAYING,
            allow_spectators=True,
        )
        .exclude(Q(host=request.user) | Q(guest=request.user))
        .select_related("host", "guest")
        .order_by("-created_at")[:10]
    )

    return render(
        request,
        "multiplayer/lobby.html",
        {
            "public_rooms": public_rooms,
            "my_rooms": my_rooms,
            "spectate_rooms": spectate_rooms,
            "has_cancellable_rooms": any(
                r.host_id == request.user.id
                and r.status == ChessRoom.Status.WAITING
                and r.guest_id is None
                for r in my_rooms
            ),
        },
    )


@login_required
def room_view(request, room_code):
    code = room_code.strip().upper()
    room = get_object_or_404(
        ChessRoom.objects.select_related("host", "guest", "game"), room_code=code
    )

    if is_room_expired(room):
        _close_waiting_rooms_queryset(
            ChessRoom.objects.filter(pk=room.pk), reason="expired"
        )
        messages.warning(request, "This room has expired because no opponent joined in time.")
        return redirect("multiplayer:lobby")

    if room.status == ChessRoom.Status.CLOSED:
        messages.warning(request, "This room has been cancelled or closed.")
        return redirect("multiplayer:lobby")

    # Auto-join if arriving directly via room link while waiting and not host
    if (
        request.user != room.host
        and room.guest is None
        and room.status == ChessRoom.Status.WAITING
        and request.GET.get("join") == "1"
    ):
        try:
            room = join_room(code, request.user)
            _notify_room_group(room.room_code, "player_joined", request.user.username)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("multiplayer:lobby")

    if not _can_view_room(request.user, room):
        messages.error(request, "You do not have permission to access this private room.")
        return redirect("multiplayer:lobby")

    if request.user == room.host:
        player_role = room.host_color
    elif request.user == room.guest:
        player_role = "black" if room.host_color == "white" else "white"
    else:
        player_role = "spectator"

    invite = room.invitations.order_by("-created_at").first()
    if invite and invite.status == GameInvitation.Status.PENDING:
        invite_url = request.build_absolute_uri(f"/online/invite/{invite.invite_token}/")
    else:
        invite_url = request.build_absolute_uri(f"/online/room/{room.room_code}/?join=1")

    return render(
        request,
        "multiplayer/room.html",
        {
            "room": room,
            "player_role": player_role,
            "invite_url": invite_url,
        },
    )


@login_required
def join_invite_view(request, token):
    invitation = get_object_or_404(
        GameInvitation.objects.select_related("room", "room__game"), invite_token=token
    )
    room = invitation.room

    if is_room_expired(room):
        _close_waiting_rooms_queryset(
            ChessRoom.objects.filter(pk=room.pk), reason="expired"
        )
        messages.error(request, "This room invitation has expired.")
        return redirect("multiplayer:lobby")

    if (
        room.status == ChessRoom.Status.CLOSED
        or invitation.status in (GameInvitation.Status.EXPIRED, GameInvitation.Status.DECLINED)
    ):
        messages.error(request, "This room invitation is no longer valid.")
        return redirect("multiplayer:lobby")

    if request.user not in (room.host, room.guest):
        if invitation.status == GameInvitation.Status.ACCEPTED or room.status != ChessRoom.Status.WAITING:
            messages.error(request, "This invitation has already been used or the room is full.")
            return redirect("multiplayer:lobby")
        try:
            room = join_room(room.room_code, request.user)
            _notify_room_group(room.room_code, "player_joined", request.user.username)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("multiplayer:lobby")

    return redirect("multiplayer:room", room_code=room.room_code)


# -------------------- REST API Views --------------------


class LobbyAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        expire_stale_rooms()
        my_rooms = get_user_active_rooms(request.user)[:15]
        public_rooms = get_open_public_challenges(request.user)[:20]
        spectate_rooms = (
            ChessRoom.objects.filter(
                status=ChessRoom.Status.PLAYING,
                allow_spectators=True,
            )
            .exclude(Q(host=request.user) | Q(guest=request.user))
            .select_related("host", "guest")
            .order_by("-created_at")[:10]
        )
        return Response(
            {
                "my_rooms": [_serialize_lobby_room(r, request.user) for r in my_rooms],
                "public_rooms": [_serialize_lobby_room(r, request.user) for r in public_rooms],
                "spectate_rooms": [_serialize_lobby_room(r, request.user) for r in spectate_rooms],
            },
            status=status.HTTP_200_OK,
        )


class RoomListCreateAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "room_create"

    def get(self, request):
        expire_stale_rooms()
        my_rooms = get_user_active_rooms(request.user)[:20]
        public_rooms = get_open_public_challenges(request.user)[:20]
        seen = set()
        combined = []
        for r in list(my_rooms) + list(public_rooms):
            if r.id not in seen:
                seen.add(r.id)
                combined.append(r)
        return Response(
            {"rooms": ChessRoomSerializer(combined, many=True).data},
            status=status.HTTP_200_OK,
        )

    def post(self, request):
        expire_stale_rooms()
        serializer = CreateRoomSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        room = create_room(
            host=request.user,
            host_color=d["host_color"],
            is_public=d["is_public"],
            is_rated=d["is_rated"],
            allow_spectators=d["allow_spectators"],
            time_control_seconds=d["time_control_seconds"],
            increment_seconds=d["increment_seconds"],
        )
        return Response(ChessRoomSerializer(room).data, status=status.HTTP_201_CREATED)


class RoomJoinAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = JoinRoomSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code = serializer.validated_data["room_code"].strip().upper()
        try:
            room = join_room(code, request.user)
        except ChessRoom.DoesNotExist:
            return Response({"detail": "Room not found."}, status=status.HTTP_404_NOT_FOUND)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        _notify_room_group(room.room_code, "player_joined", request.user.username)
        return Response(ChessRoomSerializer(room).data, status=status.HTTP_200_OK)


class RoomDetailAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, room_code):
        room = get_object_or_404(
            ChessRoom.objects.select_related("host", "guest", "game"),
            room_code=room_code.strip().upper(),
        )
        if not _can_view_room(request.user, room):
            return Response(
                {"detail": "You do not have permission to access this private room."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return Response(ChessRoomSerializer(room).data, status=status.HTTP_200_OK)


class RoomCancelAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, room_code):
        code = room_code.strip().upper()
        try:
            room = cancel_room(code, request.user)
        except ChessRoom.DoesNotExist:
            return Response({"detail": "Room not found."}, status=status.HTTP_404_NOT_FOUND)
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        _notify_room_group(room.room_code, "room_cancelled", request.user.username)
        return Response(
            {
                "detail": f"Room {room.room_code} cancelled.",
                "room": ChessRoomSerializer(room).data,
            },
            status=status.HTTP_200_OK,
        )


class ClearOldRoomsAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        expire_stale_rooms()
        cleared = clear_old_rooms(request.user)
        msg = (
            f"Cleared {cleared} unused waiting room(s)."
            if cleared > 0
            else "No unused waiting rooms to clear."
        )
        return Response(
            {"cleared_count": cleared, "detail": msg},
            status=status.HTTP_200_OK,
        )


class RoomLeaveAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, room_code):
        code = room_code.strip().upper()
        try:
            room = leave_room(code, request.user)
        except ChessRoom.DoesNotExist:
            return Response({"detail": "Room not found."}, status=status.HTTP_404_NOT_FOUND)
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)

        _notify_room_group(room.room_code, "player_left", request.user.username)
        return Response(ChessRoomSerializer(room).data, status=status.HTTP_200_OK)


class MatchmakingAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "room_create"

    def post(self, request):
        time_ctrl = int(request.data.get("time_control_seconds", 600))
        inc = int(request.data.get("increment_seconds", 5))
        room, joined = find_or_create_matchmaking(
            user=request.user,
            time_control_seconds=max(60, min(7200, time_ctrl)),
            increment_seconds=max(0, min(60, inc)),
        )
        if joined:
            _notify_room_group(room.room_code, "player_joined", request.user.username)
        return Response(
            {"joined_existing": joined, "room": ChessRoomSerializer(room).data},
            status=status.HTTP_200_OK if joined else status.HTTP_201_CREATED,
        )
