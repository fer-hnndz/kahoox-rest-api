from django.urls import re_path

from .consumers import GuestConsumer, HostConsumer


websocket_urlpatterns = [
    re_path(
        r"^ws/host/games/(?P<game_code>[0-9]{6})/$",
        HostConsumer.as_asgi(),
    ),
    re_path(
        r"^ws/guest/games/(?P<game_code>[0-9]{6})/$",
        GuestConsumer.as_asgi(),
    ),
]
