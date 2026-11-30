import hashlib
import secrets

from restapi.models import GameParticipant


def create_guest(game, nickname):
    """Create a guest participant and return (participant, raw_token)."""
    raw_token = secrets.token_urlsafe(32)
    participant = GameParticipant.objects.create(
        game=game,
        nickname=nickname,
        token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
    )
    return participant, raw_token


def participant_for_token(game, raw_token):
    if not raw_token:
        raise GameParticipant.DoesNotExist
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    return GameParticipant.objects.get(game=game, token_hash=token_hash)


def participant_from_request(game, request):
    """Resolve the guest from the Authorization header, never from the body."""
    scheme, _, raw_token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        raise GameParticipant.DoesNotExist
    return participant_for_token(game, raw_token)
