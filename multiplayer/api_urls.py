from django.urls import path

from . import views

urlpatterns = [
    path("online/lobby/", views.LobbyAPIView.as_view(), name="api_online_lobby"),
    path("online/rooms/", views.RoomListCreateAPIView.as_view(), name="api_rooms"),
    path("online/rooms/join/", views.RoomJoinAPIView.as_view(), name="api_room_join"),
    path("online/rooms/clear-old/", views.ClearOldRoomsAPIView.as_view(), name="api_room_clear_old"),
    path("online/rooms/<str:room_code>/", views.RoomDetailAPIView.as_view(), name="api_room_detail"),
    path("online/rooms/<str:room_code>/cancel/", views.RoomCancelAPIView.as_view(), name="api_room_cancel"),
    path("online/rooms/<str:room_code>/leave/", views.RoomLeaveAPIView.as_view(), name="api_room_leave"),
    path("online/matchmaking/", views.MatchmakingAPIView.as_view(), name="api_matchmaking"),
]
