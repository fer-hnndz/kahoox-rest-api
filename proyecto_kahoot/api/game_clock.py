import time
import traceback
from threading import Lock, Thread

from django.utils import timezone

from restapi.custom_types import GameStatus
from restapi.models import Game, Question

from .realtime import (
    broadcast_game,
    broadcast_host,
    correct_option_ids,
)
from .services import build_leaderboard, question_stats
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
        rows = build_leaderboard(
            game,
            previous_ranks=state.previous_ranks,
            active_only=True,
        )

        broadcast_game(
            game_code,
            "question_closed",
            {"state": state.snapshot()},
        )
        if question is not None:
            broadcast_host(
                game_code,
                "question_stats",
                question_stats(game, question),
            )
            broadcast_game(
                game_code,
                "question_revealed",
                {
                    "state": state.snapshot(),
                    "question_id": question.id,
                    "correct_option_ids": correct_option_ids(question),
                    "leaderboard": rows,
                },
            )
        broadcast_game(
            game_code,
            "leaderboard_updated",
            {"leaderboard": rows},
        )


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
