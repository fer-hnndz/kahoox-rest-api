from channels.security.websocket import OriginValidator
from django.conf import settings


class CorsAndHostsOriginValidator(OriginValidator):
    """Accept websocket origins from ALLOWED_HOSTS or CORS_ALLOWED_ORIGINS."""

    def __init__(self, application):
        super().__init__(application, list(settings.ALLOWED_HOSTS))

    def valid_origin(self, parsed_origin):
        self.allowed_origins = [
            *settings.ALLOWED_HOSTS,
            *settings.CORS_ALLOWED_ORIGINS,
        ]
        return super().valid_origin(parsed_origin)
