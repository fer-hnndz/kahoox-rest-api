from datetime import datetime

from ninja import ModelSchema, Schema

from restapi.models import Game

from .question_sets import QuestionOut


class GameOut(ModelSchema):
    class Meta:
        model = Game
        fields = [
            "code",
            "status",
            "started_at",
            "finished_at",
            "cancelled_at",
            "base_points",
            "question_order",
        ]


class GameStateOut(Schema):
    status: int
    phase: str
    current_index: int | None
    current_question_id: int | None
    question_started_at: datetime | None
    deadline: datetime | None
    question_closed_at: datetime | None
    revealed: bool
    cancelled: bool = False
    base_points: int = 1000
    server_time: datetime
    remaining_ms: int | None
    question_count: int
    answered_count: int
    score: int
    streak: int
    rank: int
    participant_count: int
    is_answered_current: bool
    can_answer: bool


class GameListRow(Schema):
    code: str
    status: int
    question_set_id: int
    question_set_title: str
    question_count: int
    participant_count: int
    accuracy: float
    started_at: datetime | None
    finished_at: datetime | None
    cancelled_at: datetime | None


class GamePage(Schema):
    items: list[GameListRow]
    total: int
    page: int
    page_size: int


class HostParticipantRow(Schema):
    id: int
    nickname: str
    avatar_color: str
    score: int
    streak: int
    rank: int
    previous_rank: int | None = None
    answered_count: int
    accuracy: float
    connected: bool


class OptionResultOut(Schema):
    option_id: int
    label: str
    count: int
    is_correct: bool


class HostGameStateOut(Schema):
    code: str
    status: int
    phase: str
    current_index: int | None
    current_question_id: int | None
    question_started_at: datetime | None
    deadline: datetime | None
    question_closed_at: datetime | None
    revealed: bool
    cancelled: bool = False
    base_points: int = 1000
    server_time: datetime
    remaining_ms: int | None
    question_count: int
    question_set_title: str
    participant_count: int
    answered_count: int
    current_question: QuestionOut | None = None
    option_counts: list[OptionResultOut] = []
    leaderboard: list[HostParticipantRow] = []


class QuestionRevealOut(Schema):
    question_id: int
    correct_option_ids: list[int]
    leaderboard: list[HostParticipantRow]


class GameLeaderboardOut(Schema):
    items: list[HostParticipantRow]
    total: int
    page: int
    page_size: int


class QuestionResultOut(Schema):
    question_id: int
    text: str
    total_answers: int
    correct_count: int
    accuracy: float
    average_elapsed_ms: float
    options: list[OptionResultOut]


class GameResultsOut(Schema):
    game_code: str
    question_set_title: str
    participant_count: int
    question_count: int
    total_answers: int
    accuracy: float
    leaderboard: list[HostParticipantRow]
    questions: list[QuestionResultOut]
