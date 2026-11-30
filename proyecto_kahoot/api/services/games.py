import secrets
import string
from datetime import timedelta

from django.shortcuts import get_object_or_404

from restapi.models import Game, Question


def owned_game(request, game_code):
    return get_object_or_404(Game, code=game_code, host=request.user)


def generate_game_code():
    alphabet = string.ascii_uppercase + string.digits
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        if not Game.objects.filter(code=code).exists():
            return code


def question_started_at(game, question_id):
    """Schedule-based server clock: started_at + time limits of prior questions."""
    order = game.question_order
    index = order.index(question_id)
    previous = Question.objects.filter(id__in=order[:index]).values_list(
        "time_limit_seconds", flat=True
    )
    return game.started_at + timedelta(seconds=sum(previous))
