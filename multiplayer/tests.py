from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase
from rest_framework import status
from rest_framework.test import APIClient

from chess_game.models import ChessGame
from config.asgi import application
from multiplayer.models import ChessRoom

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

    def test_room_creation_joining_and_unauthorized_access(self):
        create_resp = self.client_host.post(
            "/api/online/rooms/",
            {"host_color": "white", "is_public": False, "allow_spectators": False},
            format="json",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        room_code = create_resp.data["room_code"]

        # Intruder cannot view private room details
        forbidden_resp = self.client_intruder.get(f"/api/online/rooms/{room_code}/")
        self.assertEqual(forbidden_resp.status_code, status.HTTP_403_FORBIDDEN)

        # Guest joins with room code
        join_resp = self.client_guest.post(
            "/api/online/rooms/join/",
            {"room_code": room_code},
            format="json",
        )
        self.assertEqual(join_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(join_resp.data["status"], "playing")
        self.assertEqual(join_resp.data["guest"], "guest_u")

        # Intruder cannot join an already full room
        full_resp = self.client_intruder.post(
            "/api/online/rooms/join/",
            {"room_code": room_code},
            format="json",
        )
        self.assertEqual(full_resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_leaving_waiting_room_does_not_alter_elo(self):
        create_resp = self.client_host.post(
            "/api/online/rooms/", {"host_color": "white"}, format="json"
        )
        room_code = create_resp.data["room_code"]
        leave_resp = self.client_host.post(f"/api/online/rooms/{room_code}/leave/", format="json")
        self.assertEqual(leave_resp.status_code, status.HTTP_200_OK)
        room = ChessRoom.objects.get(room_code=room_code)
        self.assertEqual(room.status, ChessRoom.Status.CLOSED)
        self.assertEqual(room.game.status, ChessGame.Status.ABANDONED)
        self.host.stats.refresh_from_db()
        self.assertEqual(self.host.stats.rating, 1200)
        self.assertEqual(self.host.stats.total_games, 0)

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

    async def test_websocket_gameplay_validation_and_elo_update(self):
        # Create and join room synchronously via DB helpers
        room_code = await self._create_and_join_room()

        # Unauthenticated WebSocket rejected
        anon_comm = WebsocketCommunicator(
            application,
            f"/ws/room/{room_code}/",
            headers=[(b"origin", b"http://localhost:8000")],
        )
        connected, close_code = await anon_comm.connect()
        self.assertFalse(connected)

        # Intruder WebSocket rejected on private room
        intruder_headers = await self._ws_headers_for_user(self.intruder)
        intruder_comm = WebsocketCommunicator(
            application, f"/ws/room/{room_code}/", headers=intruder_headers
        )
        connected, close_code = await intruder_comm.connect()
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
        # Drain player_connected broadcast
        await w_comm.receive_json_from()

        b_headers = await self._ws_headers_for_user(self.guest)
        b_comm = WebsocketCommunicator(
            application, f"/ws/room/{room_code}/", headers=b_headers
        )
        b_ok, _ = await b_comm.connect()
        self.assertTrue(b_ok)
        init_b = await b_comm.receive_json_from()
        self.assertEqual(init_b["role"], "black")
        # Drain player_connected broadcasts
        await b_comm.receive_json_from()
        await w_comm.receive_json_from()

        # Play Fool's Mate (White: f2f3, Black: e7e5, White: g2g4, Black: d8h4)
        for comm, uci in (
            (w_comm, "f2f3"),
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

    @database_sync_to_async
    def _create_and_join_room(self):
        from multiplayer.services import create_room, join_room

        room = create_room(host=self.host, host_color="white", is_rated=True, allow_spectators=False)
        join_room(room.room_code, self.guest)
        return room.room_code

    @database_sync_to_async
    def _fetch_ratings(self):
        self.host.stats.refresh_from_db()
        self.guest.stats.refresh_from_db()
        return self.host.stats.rating, self.guest.stats.rating, self.guest.stats.wins
