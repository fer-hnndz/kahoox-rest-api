"""
ASGI config for backend project.

It exposes the ASGI callable as a module-level variable named ``application``.
"""

import os
import sys

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.settings")

django_asgi_application = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402

from api.routing import websocket_urlpatterns  # noqa: E402
from api.ws_origin import CorsAndHostsOriginValidator  # noqa: E402


application = ProtocolTypeRouter(
    {
        "http": django_asgi_application,
        "websocket": CorsAndHostsOriginValidator(
            URLRouter(websocket_urlpatterns)
        ),
    }
)


# In-memory realtime means the clock must live in the same process as the state.
if "test" not in sys.argv and os.getenv("GAME_CLOCK_ENABLED", "1") == "1":
    if (
        "runserver" not in sys.argv
        or os.getenv("RUN_MAIN") == "true"
        or "--noreload" in sys.argv
    ):
        from api.game_clock import start_game_clock

        start_game_clock()
