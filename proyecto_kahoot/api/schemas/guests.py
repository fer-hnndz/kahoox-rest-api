from datetime import datetime

from ninja import Schema
from pydantic import Field

from .question_sets import PublicOptionOut


class GamePublicOut(Schema):
    code: str
    title: str
    status: int
    question_count: int
    can_join: bool


class GuestQuestionOut(Schema):
    id: int
    idx: int
    text: str
    question_type: int
    time_limit_seconds: int
    image_url: str | None = None
    options: list[PublicOptionOut]
    index: int | None
    question_started_at: datetime | None
    deadline: datetime | None


AVATAR_COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"


class JoinIn(Schema):
    nickname: str = Field(min_length=1, max_length=80)
    avatar_color: str | None = Field(default=None, pattern=AVATAR_COLOR_PATTERN)


class JoinOut(Schema):
    participant_id: int
    nickname: str
    avatar_color: str
    token: str
    game_title: str
    question_count: int
    status: int


class AnswerIn(Schema):
    question_id: int
    option_ids: list[int]
    elapsed_ms: int = Field(default=0, ge=0)


class AnswerOut(Schema):
    is_correct: bool
    points_awarded: int
    streak_after: int
    score: int


class GuestAnswerResultOut(Schema):
    question_id: int
    is_correct: bool
    points_awarded: int
    streak_after: int
    score: int
    elapsed_ms: int
    answered_at: datetime
    correct_option_ids: list[int] | None = None


class LeaderboardRow(Schema):
    id: int
    nickname: str
    avatar_color: str
    score: int
    streak: int
    rank: int
    previous_rank: int | None = None
    accuracy: float
    answered_count: int
    connected: bool


class GuestMeOut(Schema):
    participant_id: int
    nickname: str
    avatar_color: str
    score: int
    streak: int
    rank: int
    answered_count: int


class GuestSummaryOut(Schema):
    participant_id: int
    nickname: str
    avatar_color: str
    score: int
    streak: int
    rank: int
    correct_count: int
    answered_count: int
    accuracy: float


class LeaderboardPage(Schema):
    items: list[LeaderboardRow]
    total: int
    page: int
    page_size: int
