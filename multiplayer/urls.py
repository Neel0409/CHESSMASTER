from django.urls import path

from . import views

app_name = "multiplayer"

urlpatterns = [
    path("", views.lobby_view, name="lobby"),
    path("room/<str:room_code>/", views.room_view, name="room"),
    path("invite/<str:token>/", views.join_invite_view, name="join_invite"),
]
