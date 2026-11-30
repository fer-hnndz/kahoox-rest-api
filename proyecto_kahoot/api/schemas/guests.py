from ninja import Schema
from pydantic import Field


class JoinIn(Schema):
    nickname: str = Field(min_length=1, max_length=80)


class JoinOut(Schema):
    participant_id: int
    nickname: str
    token: str


class AnswerIn(Schema):
    question_id: int
    option_ids: list[int]
    elapsed_ms: int = Field(default=0, ge=0)


class AnswerOut(Schema):
    is_correct: bool
    points_awarded: int
    streak_after: int
    score: int


class LeaderboardRow(Schema):
    id: int
    nickname: str
    score: int
    streak: int
