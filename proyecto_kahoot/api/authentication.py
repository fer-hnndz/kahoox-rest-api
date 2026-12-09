import hashlib

from django.utils import timezone
from ninja.errors import HttpError
from ninja.security import HttpBearer

from restapi.guest_auth import participant_for_token
from restapi.models import GameParticipant, HostToken


class HostTokenAuth(HttpBearer):
    """Bearer token created at teacher login, stored as SHA-256."""

    def authenticate(self, request, token):
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        try:
            host_token = HostToken.objects.select_related("user").get(
                token_hash=token_hash
            )
        except HostToken.DoesNotExist:
            return None

        if host_token.expires_at <= timezone.now():
            host_token.delete()
            return None

        if not host_token.user.is_active:
            return None

        request.user = host_token.user
        return host_token


class GuestToken(HttpBearer):
    """Bearer token generated server-side at join; scoped to one game."""

    def authenticate(self, request, token):
        return token


def resolve_participant(game, request):
    try:
        return participant_for_token(game, request.auth)
    except GameParticipant.DoesNotExist:
        raise HttpError(401, "Invalid guest token")
