from dataclasses import dataclass, field
from datetime import datetime, timedelta
from threading import RLock

from django.utils import timezone

from restapi.custom_types import GameStatus
from restapi.models import Question


@dataclass
class GameState:
    code: str
    phase: str = "lobby"
    question_order: list[int] = field(default_factory=list)
    current_index: int | None = None
    current_question_id: int | None = None
    question_started_at: datetime | None = None
    deadline: datetime | None = None
    revealed: bool = False

    def snapshot(self):
        return {
            "phase": self.phase,
            "current_index": self.current_index,
            "current_question_id": self.current_question_id,
            "question_started_at": (
                self.question_started_at.isoformat()
                if self.question_started_at
                else None
            ),
            "deadline": self.deadline.isoformat() if self.deadline else None,
            "revealed": self.revealed,
            "question_count": len(self.question_order),
        }


class InMemoryGameStateStore:
    """Single-process live state. Swap for Redis when running multiple workers."""

    def __init__(self):
        self._states: dict[str, GameState] = {}
        self._lock = RLock()

    def get(self, game_code):
        with self._lock:
            return self._states.get(game_code)

    def ensure(self, game):
        with self._lock:
            state = self._states.get(game.code)
            if state is not None:
                return state

            order = list(game.question_order) or list(
                game.question_set.questions.values_list("id", flat=True)
            )
            state = GameState(code=game.code, question_order=order)

            if game.status == GameStatus.RUNNING and order:
                state.phase = "question"
                state.current_index = 0
                state.current_question_id = order[0]
                state.question_started_at = timezone.now()
                state.deadline = state.question_started_at + timedelta(
                    seconds=self._time_limit(order[0])
                )
            elif game.status == GameStatus.FINISHED:
                state.phase = "finished"

            self._states[game.code] = state
            return state

    def start(self, game, order):
        with self._lock:
            state = GameState(
                code=game.code,
                phase="question",
                question_order=list(order),
                current_index=0,
                current_question_id=order[0],
                question_started_at=timezone.now(),
            )
            state.deadline = state.question_started_at + timedelta(
                seconds=self._time_limit(order[0])
            )
            self._states[game.code] = state
            return state

    def open_question(self, game, index):
        with self._lock:
            state = self._states.get(game.code) or self.ensure(game)
            if not state.question_order:
                state.question_order = list(game.question_order)
            question_id = state.question_order[index]
            state.phase = "question"
            state.current_index = index
            state.current_question_id = question_id
            state.question_started_at = timezone.now()
            state.revealed = False
            state.deadline = state.question_started_at + timedelta(
                seconds=self._time_limit(question_id)
            )
            return state

    def close(self, game_code):
        with self._lock:
            state = self._states[game_code]
            state.phase = "closed"
            return state

    def reveal(self, game_code):
        with self._lock:
            state = self._states[game_code]
            state.phase = "reveal"
            state.revealed = True
            return state

    def finish(self, game_code):
        with self._lock:
            state = self._states.get(game_code)
            if state is not None:
                state.phase = "finished"
            return state

    def delete(self, game_code):
        with self._lock:
            self._states.pop(game_code, None)

    @staticmethod
    def _time_limit(question_id):
        return (
            Question.objects.filter(pk=question_id)
            .values_list("time_limit_seconds", flat=True)
            .first()
            or 20
        )


game_state_store = InMemoryGameStateStore()
