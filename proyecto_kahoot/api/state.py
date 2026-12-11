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
    question_closed_at: datetime | None = None
    revealed: bool = False
    cancelled: bool = False
    base_points: int = 1000
    previous_ranks: dict[int, int] = field(default_factory=dict)

    def snapshot(self):
        now = timezone.now()
        remaining_ms = None
        if self.deadline is not None:
            remaining_ms = max(
                0, int((self.deadline - now).total_seconds() * 1000)
            )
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
            "question_closed_at": (
                self.question_closed_at.isoformat()
                if self.question_closed_at
                else None
            ),
            "revealed": self.revealed,
            "cancelled": self.cancelled,
            "base_points": self.base_points,
            "question_count": len(self.question_order),
            "server_time": now.isoformat(),
            "remaining_ms": remaining_ms,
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
            state = GameState(
                code=game.code,
                question_order=order,
                cancelled=game.cancelled_at is not None,
                base_points=game.base_points,
            )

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
                base_points=game.base_points,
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
            state.question_closed_at = None
            state.revealed = False
            state.deadline = state.question_started_at + timedelta(
                seconds=self._time_limit(question_id)
            )
            return state

    def close(self, game_code):
        with self._lock:
            state = self._states[game_code]
            state.phase = "closed"
            state.question_closed_at = timezone.now()
            return state

    def reveal(self, game_code):
        with self._lock:
            state = self._states[game_code]
            state.phase = "reveal"
            state.revealed = True
            if state.question_closed_at is None:
                state.question_closed_at = timezone.now()
            return state

    def auto_close(self, game_code, now=None):
        now = now or timezone.now()
        with self._lock:
            state = self._states.get(game_code)
            if (
                state is None
                or state.phase != "question"
                or state.deadline is None
                or state.deadline > now
            ):
                return None
            state.phase = "reveal"
            state.revealed = True
            state.question_closed_at = now
            return state

    def reveal_early(self, game_code, question_id, now=None):
        """Close and reveal the open question before its deadline.

        Returns None if that question is no longer open (already closed by
        the host, the clock or a concurrent answer).
        """
        now = now or timezone.now()
        with self._lock:
            state = self._states.get(game_code)
            if (
                state is None
                or state.phase != "question"
                or state.current_question_id != question_id
            ):
                return None
            state.phase = "reveal"
            state.revealed = True
            state.question_closed_at = now
            return state

    def open_question_codes(self):
        with self._lock:
            return [
                (code, state.current_question_id)
                for code, state in self._states.items()
                if state.phase == "question"
            ]

    def expired_codes(self, now=None):
        now = now or timezone.now()
        with self._lock:
            return [
                code
                for code, state in self._states.items()
                if state.phase == "question"
                and state.deadline is not None
                and state.deadline <= now
            ]

    def set_previous_ranks(self, game_code, rows):
        with self._lock:
            state = self._states.get(game_code)
            if state is not None:
                state.previous_ranks = {
                    row["id"]: row["rank"] for row in rows
                }

    def finish(self, game_code, cancelled=False):
        with self._lock:
            state = self._states.get(game_code)
            if state is not None:
                state.phase = "finished"
                state.cancelled = cancelled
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
