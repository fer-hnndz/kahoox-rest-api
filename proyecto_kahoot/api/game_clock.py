import time
import traceback
from threading import Lock, Thread

from django.utils import timezone

from restapi.custom_types import GameStatus
from restapi.models import Game, Question

from .realtime import broadcast_question_end
from .state import game_state_store


def process_expired_questions(now=None):
    """Close/reveal questions whose deadline passed. Safe to call repeatedly."""
    now = now or timezone.now()
    for game_code in game_state_store.expired_codes(now):
        state = game_state_store.auto_close(game_code, now)
        if state is None:
            continue

        game = Game.objects.filter(
            code=game_code, status=GameStatus.RUNNING
        ).first()
        if game is None:
            continue

        question = (
            Question.objects.filter(pk=state.current_question_id)
            .prefetch_related("options")
            .first()
        )
        broadcast_question_end(game, state, question)


_clock_lock = Lock()
_clock_started = False


def start_game_clock():
    global _clock_started
    with _clock_lock:
        if _clock_started:
            return
        _clock_started = True

    thread = Thread(target=_run_forever, name="game-clock", daemon=True)
    thread.start()


def _run_forever():
    while True:
        time.sleep(0.5)
        try:
            process_expired_questions()
        except Exception:
            traceback.print_exc()
