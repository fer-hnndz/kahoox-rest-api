from ninja.errors import HttpError
from ninja.security import HttpBearer

from restapi.guest_auth import participant_for_token
from restapi.models import GameParticipant


class GuestToken(HttpBearer):
    """Bearer token generated server-side at join; scoped to one game."""

    def authenticate(self, request, token):
        return token


def resolve_participant(game, request):
    try:
        return participant_for_token(game, request.auth)
    except GameParticipant.DoesNotExist:
        raise HttpError(401, "Invalid guest token")
