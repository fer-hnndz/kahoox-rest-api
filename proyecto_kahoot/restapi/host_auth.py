import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from restapi.models import HostToken


def create_host_token(user):
    """Create a teacher token and return the raw value once."""
    raw_token = secrets.token_urlsafe(32)
    ttl_days = int(getattr(settings, "HOST_TOKEN_TTL_DAYS", 7))
    HostToken.objects.create(
        user=user,
        token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
        expires_at=timezone.now() + timedelta(days=ttl_days),
    )
    return raw_token
