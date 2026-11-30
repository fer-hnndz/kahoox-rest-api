from ninja import ModelSchema, Schema

from restapi.models import Game


class GameOut(ModelSchema):
    class Meta:
        model = Game
        fields = [
            "code",
            "status",
            "started_at",
            "finished_at",
            "base_points",
            "question_order",
        ]


class GameStateOut(Schema):
    status: int
    current_index: int | None
    current_question_id: int | None
    question_count: int
    answered_count: int
    score: int
    streak: int
