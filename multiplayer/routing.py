from django.urls import re_path

from .consumers import ChessRoomConsumer

websocket_urlpatterns = [
    re_path(r"^ws/room/(?P<room_code>[A-Za-z0-9]+)/$", ChessRoomConsumer.as_asgi()),
]
