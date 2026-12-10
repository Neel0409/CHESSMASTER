from datetime import timedelta
from unittest.mock import AsyncMock, patch

from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.backends.postgresql.base import DatabaseWrapper as PostgresDatabaseWrapper
from django.test import TransactionTestCase
from django.utils import timezone
from redis.exceptions import TimeoutError as RedisTimeoutError
from rest_framework import status
from rest_framework.test import APIClient

from chess_game.models import ChessGame
from chess_game.services import resign_game, submit_move
from config.asgi import application
from multiplayer.models import ChessRoom, GameInvitation
from multiplayer.services import cancel_room, expire_stale_rooms, join_room

User = get_user_model()


class MultiplayerRoomAndWebSocketTests(TransactionTestCase):
    def setUp(self):
        self.host = User.objects.create_user("host_u", "host@example.com", "StrongPass123!")
        self.guest = User.objects.create_user("guest_u", "guest@example.com", "StrongPass123!")
        self.intruder = User.objects.create_user("intruder_u", "intr@example.com", "StrongPass123!")
        self.client_host = APIClient()
        self.client_guest = APIClient()
        self.client_intruder = APIClient()
        self.client_host.force_authenticate(user=self.host)
        self.client_guest.force_authenticate(user=self.guest)
        self.client_intruder.force_authenticate(user=self.intruder)

    def test_room_creation_joining_invalid_code_and_unauthorized_access(self):
        create_resp = self.client_host.post(
            "/api/online/rooms/",
            {"host_color": "white", "is_public": False, "allow_spectators": False},
            format="json",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        room_code = create_resp.data["room_code"]
        self.assertEqual(len(room_code), 8)
        self.assertEqual(create_resp.data["status"], "waiting")

        # Invalid room code returns 404
        bad_join = self.client_guest.post(
            "/api/online/rooms/join/",
            {"room_code": "INVALID9"},
            format="json",
        )
        self.assertEqual(bad_join.status_code, status.HTTP_404_NOT_FOUND)

        # Intruder cannot view private room details
        forbidden_resp = self.client_intruder.get(f"/api/online/rooms/{room_code}/")
        self.assertEqual(forbidden_resp.status_code, status.HTTP_403_FORBIDDEN)

        # Guest joins with room code -> waiting becomes playing, colors assigned
        join_resp = self.client_guest.post(
            "/api/online/rooms/join/",
            {"room_code": room_code},
            format="json",
        )
        self.assertEqual(join_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(join_resp.data["status"], "playing")
        self.assertEqual(join_resp.data["host"], "host_u")
        self.assertEqual(join_resp.data["guest"], "guest_u")
        self.assertEqual(join_resp.data["game"]["white_player"], "host_u")
        self.assertEqual(join_resp.data["game"]["black_player"], "guest_u")
        self.assertEqual(join_resp.data["game"]["status"], "active")

        # Intruder cannot join an already full room
        full_resp = self.client_intruder.post(
            "/api/online/rooms/join/",
            {"room_code": room_code},
            format="json",
        )
        self.assertEqual(full_resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_leaving_waiting_and_playing_room_and_unauthorized_leave(self):
        # 1. Waiting room leave by host closes room without error or ELO change
        create_resp = self.client_host.post(
            "/api/online/rooms/", {"host_color": "white"}, format="json"
        )
        waiting_code = create_resp.data["room_code"]

        # Intruder cannot leave someone else's room
        unauth_leave = self.client_intruder.post(
            f"/api/online/rooms/{waiting_code}/leave/", format="json"
        )
        self.assertEqual(unauth_leave.status_code, status.HTTP_403_FORBIDDEN)

        leave_resp = self.client_host.post(
            f"/api/online/rooms/{waiting_code}/leave/", format="json"
        )
        self.assertEqual(leave_resp.status_code, status.HTTP_200_OK)
        room = ChessRoom.objects.get(room_code=waiting_code)
        self.assertEqual(room.status, ChessRoom.Status.CLOSED)
        self.assertEqual(room.game.status, ChessGame.Status.ABANDONED)
        self.host.stats.refresh_from_db()
        self.assertEqual(self.host.stats.rating, 1200)
        self.assertEqual(self.host.stats.total_games, 0)

        # 2. Active playing room leave forfeits match cleanly
        play_code = self.client_host.post(
            "/api/online/rooms/", {"host_color": "white"}, format="json"
        ).data["room_code"]
        self.client_guest.post(
            "/api/online/rooms/join/", {"room_code": play_code}, format="json"
        )
        leave_playing = self.client_guest.post(
            f"/api/online/rooms/{play_code}/leave/", format="json"
        )
        self.assertEqual(leave_playing.status_code, status.HTTP_200_OK)
        finished_room = ChessRoom.objects.get(room_code=play_code)
        self.assertEqual(finished_room.status, ChessRoom.Status.FINISHED)
        self.assertEqual(finished_room.game.status, ChessGame.Status.COMPLETED)
        self.assertEqual(finished_room.game.termination_reason, "resignation")
        self.assertEqual(finished_room.game.winner, self.host)

    def test_room_cannot_exceed_two_players_and_rejoin_is_idempotent(self):
        create_resp = self.client_host.post(
            "/api/online/rooms/", {"host_color": "white"}, format="json"
        )
        room_code = create_resp.data["room_code"]

        # Guest joins once -> succeeds
        joined = join_room(room_code, self.guest)
        self.assertEqual(joined.status, ChessRoom.Status.PLAYING)
        self.assertEqual(joined.guest, self.guest)
        self.assertEqual(joined.game.black_player, self.guest)
        self.assertEqual(joined.game.status, ChessGame.Status.ACTIVE)

        # Guest or host rejoining is idempotent
        rejoined = join_room(room_code, self.guest)
        self.assertEqual(rejoined.guest, self.guest)

        # Third user attempting to join is rejected; room remains locked to host + guest
        with self.assertRaises(ValueError):
            join_room(room_code, self.intruder)

        room = ChessRoom.objects.get(room_code=room_code)
        self.assertEqual(room.host, self.host)
        self.assertEqual(room.guest, self.guest)

    def test_postgresql_select_for_update_of_self_avoids_outer_join_lock(self):
        pg_conn = PostgresDatabaseWrapper(
            {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": "chessmaster",
                "USER": "",
                "PASSWORD": "",
                "HOST": "",
                "PORT": "",
                "TIME_ZONE": None,
                "CONN_HEALTH_CHECKS": False,
                "CONN_MAX_AGE": 0,
                "AUTOCOMMIT": True,
                "ATOMIC_REQUESTS": False,
                "OPTIONS": {},
            }
        )
        with patch.object(pg_conn, "get_autocommit", return_value=False):
            qs = (
                ChessRoom.objects.select_for_update(of=("self",))
                .select_related("game", "host", "guest")
                .filter(room_code="ABC12345")
            )
            sql, _ = qs.query.get_compiler(connection=pg_conn).as_sql()
            self.assertIn("LEFT OUTER JOIN", sql)
            self.assertIn('FOR UPDATE OF "multiplayer_chessroom"', sql)

            mm_qs = ChessRoom.objects.select_for_update(of=("self",), skip_locked=True).filter(
                status=ChessRoom.Status.WAITING
            )
            mm_sql, _ = mm_qs.query.get_compiler(connection=pg_conn).as_sql()
            self.assertIn('FOR UPDATE OF "multiplayer_chessroom" SKIP LOCKED', mm_sql)

    def test_redis_channel_layer_production_timeout_configuration(self):
        from channels_redis.core import RedisChannelLayer

        from config.settings import REST_FRAMEWORK

        self.assertIn("auth", REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"])

        layer = RedisChannelLayer(
            hosts=[
                {
                    "address": "redis://localhost:6379/0",
                    "socket_timeout": 15.0,
                    "socket_connect_timeout": 10.0,
                    "retry_on_timeout": True,
                    "health_check_interval": 30,
                    "socket_keepalive": True,
                    "max_connections": 35,
                }
            ],
            capacity=1500,
            expiry=30,
        )
        pool = layer.create_pool(0)
        self.assertGreater(pool.connection_kwargs["socket_timeout"], layer.brpop_timeout)
        self.assertEqual(pool.connection_kwargs["socket_connect_timeout"], 10.0)
        self.assertTrue(pool.connection_kwargs["retry_on_timeout"])
        self.assertEqual(pool.connection_kwargs["health_check_interval"], 30)
        self.assertTrue(pool.connection_kwargs["socket_keepalive"])

    async def _ws_headers_for_user(self, user):
        from django.test import Client

        def _login_session():
            c = Client()
            c.force_login(user)
            return c.cookies["sessionid"].value

        session_key = await database_sync_to_async(_login_session)()
        return [
            (b"cookie", f"sessionid={session_key}".encode()),
            (b"origin", b"http://localhost:8000"),
        ]

    async def test_websocket_gameplay_validation_reconnect_and_elo_update(self):
        room_code = await self._create_and_join_room()

        # Unauthenticated WebSocket rejected
        anon_comm = WebsocketCommunicator(
            application,
            f"/ws/room/{room_code}/",
            headers=[(b"origin", b"http://localhost:8000")],
        )
        connected, _ = await anon_comm.connect()
        self.assertFalse(connected)

        # Intruder WebSocket rejected on private room
        intruder_headers = await self._ws_headers_for_user(self.intruder)
        intruder_comm = WebsocketCommunicator(
            application, f"/ws/room/{room_code}/", headers=intruder_headers
        )
        connected, _ = await intruder_comm.connect()
        self.assertFalse(connected)

        # Host (White) and Guest (Black) connect
        w_headers = await self._ws_headers_for_user(self.host)
        w_comm = WebsocketCommunicator(
            application, f"/ws/room/{room_code}/", headers=w_headers
        )
        w_ok, _ = await w_comm.connect()
        self.assertTrue(w_ok)
        init_w = await w_comm.receive_json_from()
        self.assertEqual(init_w["role"], "white")
        await w_comm.receive_json_from()

        b_headers = await self._ws_headers_for_user(self.guest)
        b_comm = WebsocketCommunicator(
            application, f"/ws/room/{room_code}/", headers=b_headers
        )
        b_ok, _ = await b_comm.connect()
        self.assertTrue(b_ok)
        init_b = await b_comm.receive_json_from()
        self.assertEqual(init_b["role"], "black")
        await b_comm.receive_json_from()
        await w_comm.receive_json_from()

        # Out-of-turn move by Black rejected cleanly without closing connection
        await b_comm.send_json_to({"action": "make_move", "uci": "e7e5"})
        err_msg = await b_comm.receive_json_from()
        self.assertEqual(err_msg["type"], "error")

        # White plays f2f3, both receive update
        await w_comm.send_json_to({"action": "make_move", "uci": "f2f3"})
        await w_comm.receive_json_from()
        await b_comm.receive_json_from()

        # Black disconnects and reconnects safely, receiving synced FEN/moves
        await b_comm.disconnect()
        dc_msg = await w_comm.receive_json_from()
        self.assertEqual(dc_msg["event"], "player_disconnected")

        b_comm = WebsocketCommunicator(
            application, f"/ws/room/{room_code}/", headers=b_headers
        )
        b_reok, _ = await b_comm.connect()
        self.assertTrue(b_reok)
        reinit_b = await b_comm.receive_json_from()
        self.assertEqual(len(reinit_b["game"]["moves"]), 1)
        self.assertEqual(reinit_b["game"]["turn"], "black")
        await b_comm.receive_json_from()
        await w_comm.receive_json_from()

        # Complete Fool's Mate: Black e7e5, White g2g4, Black d8h4
        for comm, uci in (
            (b_comm, "e7e5"),
            (w_comm, "g2g4"),
            (b_comm, "d8h4"),
        ):
            await comm.send_json_to({"action": "make_move", "uci": uci})
            msg_w = await w_comm.receive_json_from()
            msg_b = await b_comm.receive_json_from()
            self.assertEqual(msg_w["type"], "room_state")
            self.assertEqual(msg_b["type"], "room_state")

        self.assertEqual(msg_b["game"]["status"], "completed")
        self.assertEqual(msg_b["game"]["result"], "0-1")
        self.assertEqual(msg_b["game"]["termination_reason"], "checkmate")

        # Verify ELO ratings & stats updated for both players
        w_rating, b_rating, b_wins = await self._fetch_ratings()
        self.assertLess(w_rating, 1200)
        self.assertGreater(b_rating, 1200)
        self.assertEqual(b_wins, 1)

        await w_comm.disconnect()
        await b_comm.disconnect()

    async def test_websocket_survives_temporary_redis_timeout_on_group_send(self):
        room_code = await self._create_and_join_room()
        w_headers = await self._ws_headers_for_user(self.host)
        w_comm = WebsocketCommunicator(
            application, f"/ws/room/{room_code}/", headers=w_headers
        )
        w_ok, _ = await w_comm.connect()
        self.assertTrue(w_ok)
        await w_comm.receive_json_from()
        await w_comm.receive_json_from()

        from channels.layers import channel_layers

        default_layer = channel_layers["default"]
        with patch.object(
            default_layer,
            "group_send",
            new=AsyncMock(side_effect=RedisTimeoutError("Timeout reading from redis:6379")),
        ):
            await w_comm.send_json_to({"action": "make_move", "uci": "e2e4"})
            state_msg = await w_comm.receive_json_from()
            warn_msg = await w_comm.receive_json_from()
            self.assertEqual(state_msg["type"], "room_state")
            self.assertEqual(len(state_msg["game"]["moves"]), 1)
            self.assertEqual(warn_msg["type"], "error")

        await w_comm.disconnect()

    def test_cancel_own_waiting_room_and_prevent_other_user_or_active_cancel(self):
        cache.clear()
        create_resp = self.client_host.post(
            "/api/online/rooms/",
            {"host_color": "white", "is_public": True},
            format="json",
        )
        room_code = create_resp.data["room_code"]

        # Another user cannot cancel host's room
        unauth = self.client_intruder.post(f"/api/online/rooms/{room_code}/cancel/", format="json")
        self.assertEqual(unauth.status_code, status.HTTP_403_FORBIDDEN)

        # Host cancels their own waiting room -> disappears from lobby & cannot be joined
        cancel_resp = self.client_host.post(f"/api/online/rooms/{room_code}/cancel/", format="json")
        self.assertEqual(cancel_resp.status_code, status.HTTP_200_OK)

        room = ChessRoom.objects.get(room_code=room_code)
        self.assertEqual(room.status, ChessRoom.Status.CLOSED)
        self.assertEqual(room.game.status, ChessGame.Status.ABANDONED)
        self.assertEqual(
            room.invitations.first().status, GameInvitation.Status.EXPIRED
        )

        # Cancelled room cannot be joined
        join_cancelled = self.client_guest.post(
            "/api/online/rooms/join/", {"room_code": room_code}, format="json"
        )
        self.assertEqual(join_cancelled.status_code, status.HTTP_400_BAD_REQUEST)

        # Cancelled room disappears from both my_rooms and public_rooms immediately
        lobby_host = self.client_host.get("/api/online/lobby/").data
        lobby_guest = self.client_guest.get("/api/online/lobby/").data
        self.assertEqual(lobby_host["my_rooms"], [])
        self.assertEqual(lobby_guest["public_rooms"], [])

        # Active playing room cannot be cancelled
        active_code = self.client_host.post(
            "/api/online/rooms/", {"host_color": "white"}, format="json"
        ).data["room_code"]
        self.client_guest.post("/api/online/rooms/join/", {"room_code": active_code}, format="json")
        active_cancel = self.client_host.post(
            f"/api/online/rooms/{active_code}/cancel/", format="json"
        )
        self.assertEqual(active_cancel.status_code, status.HTTP_400_BAD_REQUEST)

    def test_clear_old_rooms_only_clears_users_eligible_waiting_rooms(self):
        cache.clear()
        # Host has 2 waiting rooms + 1 active playing room
        w1 = self.client_host.post("/api/online/rooms/", {"host_color": "white"}, format="json").data["room_code"]
        w2 = self.client_host.post("/api/online/rooms/", {"host_color": "black", "is_public": True}, format="json").data["room_code"]
        active_code = self.client_host.post("/api/online/rooms/", {"host_color": "white"}, format="json").data["room_code"]
        self.client_guest.post("/api/online/rooms/join/", {"room_code": active_code}, format="json")

        # Intruder also has a waiting room that must NOT be affected
        other_w = self.client_intruder.post("/api/online/rooms/", {"host_color": "white"}, format="json").data["room_code"]

        clear_resp = self.client_host.post("/api/online/rooms/clear-old/", format="json")
        self.assertEqual(clear_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(clear_resp.data["cleared_count"], 2)

        self.assertEqual(ChessRoom.objects.get(room_code=w1).status, ChessRoom.Status.CLOSED)
        self.assertEqual(ChessRoom.objects.get(room_code=w2).status, ChessRoom.Status.CLOSED)
        self.assertEqual(ChessRoom.objects.get(room_code=active_code).status, ChessRoom.Status.PLAYING)
        self.assertEqual(ChessRoom.objects.get(room_code=other_w).status, ChessRoom.Status.WAITING)

    def test_auto_expiration_protects_active_and_completed_games_and_invalidates_invites(self):
        cache.clear()
        # 1. Expired public waiting room + invitation
        exp_code = self.client_host.post(
            "/api/online/rooms/", {"host_color": "white", "is_public": True}, format="json"
        ).data["room_code"]
        exp_room = ChessRoom.objects.get(room_code=exp_code)
        exp_invite = exp_room.invitations.first()
        ChessRoom.objects.filter(pk=exp_room.pk).update(
            created_at=timezone.now() - timedelta(minutes=45)
        )

        # 2. Old active match (even disconnected) must NEVER auto-expire
        act_code = self.client_host.post(
            "/api/online/rooms/", {"host_color": "white"}, format="json"
        ).data["room_code"]
        self.client_guest.post("/api/online/rooms/join/", {"room_code": act_code}, format="json")
        ChessRoom.objects.filter(room_code=act_code).update(
            created_at=timezone.now() - timedelta(minutes=120),
            host_connected=False,
            guest_connected=False,
        )

        # 3. Completed match history must remain intact
        done_code = self.client_host.post(
            "/api/online/rooms/", {"host_color": "white"}, format="json"
        ).data["room_code"]
        self.client_guest.post("/api/online/rooms/join/", {"room_code": done_code}, format="json")
        done_room = ChessRoom.objects.get(room_code=done_code)
        submit_move(done_room.game_id, user=self.host, uci="e2e4")
        resign_game(done_room.game_id, user=self.guest)

        # Public listing triggers cleanup; expired challenge disappears
        lobby_data = self.client_guest.get("/api/online/lobby/").data
        public_codes = [r["room_code"] for r in lobby_data["public_rooms"]]
        self.assertNotIn(exp_code, public_codes)

        # Force check ensures expired room/invite are marked closed/expired
        expire_stale_rooms(force=True)
        exp_room.refresh_from_db()
        exp_invite.refresh_from_db()
        self.assertEqual(exp_room.status, ChessRoom.Status.CLOSED)
        self.assertEqual(exp_invite.status, GameInvitation.Status.EXPIRED)

        # Expired invitation URL cannot be accepted
        self.client.force_login(self.guest)
        invite_resp = self.client.get(f"/online/invite/{exp_invite.invite_token}/")
        self.assertEqual(invite_resp.status_code, 302)
        self.assertIn("/online/", invite_resp.url)
        exp_room.refresh_from_db()
        self.assertIsNone(exp_room.guest)

        # Active match is still PLAYING
        self.assertEqual(ChessRoom.objects.get(room_code=act_code).status, ChessRoom.Status.PLAYING)

        # Completed match & moves remain intact
        done_game = ChessGame.objects.get(pk=done_room.game_id)
        self.assertEqual(done_game.status, ChessGame.Status.COMPLETED)
        self.assertEqual(done_game.moves.count(), 1)
        detail_resp = self.client.get(f"/game/{done_game.id}/")
        self.assertEqual(detail_resp.status_code, 200)

    def test_cancel_and_join_ordering_safety(self):
        # Case A: Cancel happens before join -> join is rejected
        c1 = self.client_host.post("/api/online/rooms/", {"host_color": "white"}, format="json").data["room_code"]
        cancel_room(c1, self.host)
        with self.assertRaises(ValueError):
            join_room(c1, self.guest)

        # Case B: Join happens before cancel -> cancel is rejected
        c2 = self.client_host.post("/api/online/rooms/", {"host_color": "white"}, format="json").data["room_code"]
        join_room(c2, self.guest)
        with self.assertRaises(ValueError):
            cancel_room(c2, self.host)

    @database_sync_to_async
    def _create_and_join_room(self):
        from multiplayer.services import create_room

        room = create_room(host=self.host, host_color="white", is_rated=True, allow_spectators=False)
        join_room(room.room_code, self.guest)
        return room.room_code

    @database_sync_to_async
    def _fetch_ratings(self):
        self.host.stats.refresh_from_db()
        self.guest.stats.refresh_from_db()
        return self.host.stats.rating, self.guest.stats.rating, self.guest.stats.wins
