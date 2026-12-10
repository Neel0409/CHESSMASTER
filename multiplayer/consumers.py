import json
import logging

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.core.exceptions import ObjectDoesNotExist

from accounts.models import UserProfile
from chess_game.services import (
    claim_timeout,
    get_game_state_payload,
    offer_draw,
    resign_game,
    respond_draw,
    submit_move,
)

from .models import ChessRoom
from .services import is_room_expired

logger = logging.getLogger(__name__)


class ChessRoomConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.room_code = self.scope["url_route"]["kwargs"]["room_code"].upper()
        self.room_group_name = f"chess_room_{self.room_code}"
        self.user = self.scope.get("user")
        self._joined_group = False

        if not self.user or not self.user.is_authenticated:
            await self.close(code=4401)
            return

        auth_info = await self._authorize_and_mark_connected(True)
        if not auth_info["allowed"]:
            await self.close(code=4403)
            return

        self.role = auth_info["role"]
        try:
            await self.channel_layer.group_add(self.room_group_name, self.channel_name)
            self._joined_group = True
        except Exception as exc:
            logger.error(
                "Channel layer error on connect for room %s (%s): %s",
                self.room_code,
                type(exc).__name__,
                exc,
            )
            if self.role in ("white", "black"):
                await self._authorize_and_mark_connected(False)
            await self.close(code=4503)
            return

        await self.accept()

        payload = await self._get_room_state_payload()
        await self.send(
            text_data=json.dumps(
                {
                    "type": "room_state",
                    "role": self.role,
                    "room": payload["room"],
                    "game": payload["game"],
                }
            )
        )
        await self._safe_group_send(
            {
                "type": "broadcast_room_state",
                "event": "player_connected",
                "actor": self.user.username,
            }
        )

    async def disconnect(self, close_code):
        if hasattr(self, "user") and self.user and self.user.is_authenticated and hasattr(self, "role"):
            if self.role in ("white", "black"):
                await self._authorize_and_mark_connected(False)
                if self._joined_group:
                    await self._safe_group_send(
                        {
                            "type": "broadcast_room_state",
                            "event": "player_disconnected",
                            "actor": self.user.username,
                        }
                    )
        if self._joined_group and hasattr(self, "room_group_name"):
            try:
                await self.channel_layer.group_discard(self.room_group_name, self.channel_name)
            except Exception as exc:
                logger.warning(
                    "Channel layer error on disconnect for room %s (%s): %s",
                    getattr(self, "room_code", "?"),
                    type(exc).__name__,
                    exc,
                )

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data:
            return
        try:
            data = json.loads(text_data)
        except json.JSONDecodeError:
            await self._send_error("Invalid JSON payload.")
            return

        action = data.get("action")
        if action == "ping":
            await self.send(text_data=json.dumps({"type": "pong"}))
            return

        if action == "sync":
            payload = await self._get_room_state_payload()
            await self.send(
                text_data=json.dumps(
                    {
                        "type": "room_state",
                        "role": self.role,
                        "room": payload["room"],
                        "game": payload["game"],
                    }
                )
            )
            return

        if action == "chat":
            msg = str(data.get("message", "")).strip()[:250]
            if msg:
                ok = await self._safe_group_send(
                    {
                        "type": "broadcast_chat",
                        "username": self.user.username,
                        "role": self.role,
                        "message": msg,
                    }
                )
                if not ok:
                    await self._send_error("Chat broadcast temporarily unavailable.")
            return

        if self.role not in ("white", "black"):
            await self._send_error("Spectators cannot perform game actions.")
            return

        if action == "make_move":
            res = await self._handle_make_move(data)
            if not res["ok"]:
                await self._send_error(res["error"])
                return
            await self._broadcast_or_fallback_self("move_made")
        elif action == "resign":
            res = await self._handle_resign()
            if not res["ok"]:
                await self._send_error(res["error"])
                return
            await self._broadcast_or_fallback_self("game_resigned")
        elif action == "offer_draw":
            res = await self._handle_offer_draw()
            if not res["ok"]:
                await self._send_error(res["error"])
                return
            await self._broadcast_or_fallback_self("draw_offered")
        elif action == "respond_draw":
            accept = bool(data.get("accept", False))
            res = await self._handle_respond_draw(accept)
            if not res["ok"]:
                await self._send_error(res["error"])
                return
            await self._broadcast_or_fallback_self("draw_accepted" if accept else "draw_declined")
        elif action == "claim_timeout":
            res = await self._handle_claim_timeout()
            if not res["ok"]:
                await self._send_error(res["error"])
                return
            await self._broadcast_or_fallback_self("timeout")
        else:
            await self._send_error("Unknown WebSocket action.")

    async def _safe_group_send(self, event_payload: dict) -> bool:
        try:
            await self.channel_layer.group_send(self.room_group_name, event_payload)
            return True
        except Exception as exc:
            logger.error(
                "Channel layer group_send failed for room %s (%s): %s",
                self.room_code,
                type(exc).__name__,
                exc,
            )
            return False

    async def _broadcast_or_fallback_self(self, event_name: str) -> None:
        sent = await self._safe_group_send(
            {
                "type": "broadcast_room_state",
                "event": event_name,
                "actor": self.user.username,
            }
        )
        if not sent:
            payload = await self._get_room_state_payload()
            await self.send(
                text_data=json.dumps(
                    {
                        "type": "room_state",
                        "event": event_name,
                        "actor": self.user.username,
                        "role": self.role,
                        "room": payload["room"],
                        "game": payload["game"],
                    }
                )
            )
            await self._send_error("Real-time opponent sync delayed; please refresh if needed.")

    async def broadcast_room_state(self, event):
        payload = await self._get_room_state_payload()
        await self.send(
            text_data=json.dumps(
                {
                    "type": "room_state",
                    "event": event.get("event", "sync"),
                    "actor": event.get("actor", ""),
                    "role": self.role,
                    "room": payload["room"],
                    "game": payload["game"],
                }
            )
        )

    async def broadcast_chat(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "chat",
                    "username": event["username"],
                    "role": event["role"],
                    "message": event["message"],
                }
            )
        )

    async def _send_error(self, detail: str):
        await self.send(text_data=json.dumps({"type": "error", "detail": detail}))

    @database_sync_to_async
    def _authorize_and_mark_connected(self, connected: bool):
        try:
            room = ChessRoom.objects.select_related("host", "guest").get(room_code=self.room_code)
        except ObjectDoesNotExist:
            return {"allowed": False, "role": None}

        if connected and (room.status == ChessRoom.Status.CLOSED or is_room_expired(room)):
            return {"allowed": False, "role": None}

        role = None
        if self.user == room.host:
            role = room.host_color
            room.host_connected = connected
            room.save(update_fields=["host_connected", "updated_at"])
        elif self.user == room.guest:
            role = "black" if room.host_color == "white" else "white"
            room.guest_connected = connected
            room.save(update_fields=["guest_connected", "updated_at"])
        elif room.allow_spectators:
            role = "spectator"
        else:
            return {"allowed": False, "role": None}

        UserProfile.objects.filter(user=self.user).update(is_online=connected)
        return {"allowed": True, "role": role}

    @database_sync_to_async
    def _get_room_state_payload(self):
        room = ChessRoom.objects.select_related("host", "guest", "game").get(
            room_code=self.room_code
        )
        white_connected = room.host_connected if room.host_color == "white" else room.guest_connected
        black_connected = room.guest_connected if room.host_color == "white" else room.host_connected
        room_info = {
            "room_code": room.room_code,
            "status": room.status,
            "host": room.host.username,
            "guest": room.guest.username if room.guest else None,
            "host_color": room.host_color,
            "is_public": room.is_public,
            "is_rated": room.is_rated,
            "allow_spectators": room.allow_spectators,
            "white_connected": white_connected,
            "black_connected": black_connected,
            "time_control_seconds": room.time_control_seconds,
            "increment_seconds": room.increment_seconds,
        }
        game_info = get_game_state_payload(room.game) if room.game else None
        return {"room": room_info, "game": game_info}

    @database_sync_to_async
    def _handle_make_move(self, data):
        try:
            room = ChessRoom.objects.select_related("game").get(room_code=self.room_code)
            if not room.game or room.status != ChessRoom.Status.PLAYING:
                return {"ok": False, "error": "Match has not started yet."}
            submit_move(
                game_id=room.game_id,
                user=self.user,
                uci=str(data.get("uci", "")),
                from_square=str(data.get("from_square", "")),
                to_square=str(data.get("to_square", "")),
                promotion=str(data.get("promotion", "")),
            )
            return {"ok": True}
        except (ValueError, PermissionError) as exc:
            return {"ok": False, "error": str(exc)}

    @database_sync_to_async
    def _handle_resign(self):
        try:
            room = ChessRoom.objects.select_related("game").get(room_code=self.room_code)
            if not room.game:
                return {"ok": False, "error": "No active game."}
            resign_game(room.game_id, user=self.user)
            return {"ok": True}
        except (ValueError, PermissionError) as exc:
            return {"ok": False, "error": str(exc)}

    @database_sync_to_async
    def _handle_offer_draw(self):
        try:
            room = ChessRoom.objects.select_related("game").get(room_code=self.room_code)
            if not room.game:
                return {"ok": False, "error": "No active game."}
            offer_draw(room.game_id, user=self.user)
            return {"ok": True}
        except (ValueError, PermissionError) as exc:
            return {"ok": False, "error": str(exc)}

    @database_sync_to_async
    def _handle_respond_draw(self, accept: bool):
        try:
            room = ChessRoom.objects.select_related("game").get(room_code=self.room_code)
            if not room.game:
                return {"ok": False, "error": "No active game."}
            respond_draw(room.game_id, accept=accept, user=self.user)
            return {"ok": True}
        except (ValueError, PermissionError) as exc:
            return {"ok": False, "error": str(exc)}

    @database_sync_to_async
    def _handle_claim_timeout(self):
        try:
            room = ChessRoom.objects.select_related("game").get(room_code=self.room_code)
            if not room.game:
                return {"ok": False, "error": "No active game."}
            claim_timeout(room.game_id, user=self.user)
            return {"ok": True}
        except (ValueError, PermissionError) as exc:
            return {"ok": False, "error": str(exc)}
