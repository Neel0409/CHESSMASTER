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
from .services import create_room, find_or_create_matchmaking, join_room, leave_room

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


# -------------------- Web Page Views --------------------


@login_required
def lobby_view(request):
    public_rooms = (
        ChessRoom.objects.filter(
            status=ChessRoom.Status.WAITING,
            is_public=True,
            guest__isnull=True,
        )
        .select_related("host", "host__stats")
        .order_by("-created_at")[:20]
    )
    my_rooms = (
        ChessRoom.objects.filter(
            Q(host=request.user) | Q(guest=request.user),
            status__in=[ChessRoom.Status.WAITING, ChessRoom.Status.PLAYING],
        )
        .select_related("host", "guest", "game")
        .order_by("-created_at")[:10]
    )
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
        },
    )


@login_required
def room_view(request, room_code):
    code = room_code.strip().upper()
    room = get_object_or_404(
        ChessRoom.objects.select_related("host", "guest", "game"), room_code=code
    )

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
    invite_url = ""
    if invite:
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
        GameInvitation.objects.select_related("room"), invite_token=token
    )
    room = invitation.room
    if room.status == ChessRoom.Status.CLOSED:
        messages.error(request, "This room has been closed.")
        return redirect("multiplayer:lobby")

    if request.user not in (room.host, room.guest):
        try:
            room = join_room(room.room_code, request.user)
            if invitation.status == GameInvitation.Status.PENDING:
                invitation.status = GameInvitation.Status.ACCEPTED
                invitation.responded_at = timezone.now()
                invitation.save(update_fields=["status", "responded_at"])
            _notify_room_group(room.room_code, "player_joined", request.user.username)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("multiplayer:lobby")

    return redirect("multiplayer:room", room_code=room.room_code)


# -------------------- REST API Views --------------------


class RoomListCreateAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "room_create"

    def get(self, request):
        rooms = (
            ChessRoom.objects.filter(
                Q(status=ChessRoom.Status.WAITING, is_public=True)
                | Q(host=request.user)
                | Q(guest=request.user)
            )
            .select_related("host", "guest", "game")
            .distinct()
            .order_by("-created_at")[:30]
        )
        return Response(
            {"rooms": ChessRoomSerializer(rooms, many=True).data},
            status=status.HTTP_200_OK,
        )

    def post(self, request):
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
