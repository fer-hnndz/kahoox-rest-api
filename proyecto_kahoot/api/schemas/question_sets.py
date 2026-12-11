from ninja import ModelSchema, Schema
from pydantic import Field

from restapi.custom_types import QuestionSetVisibility, QuestionType
from restapi.models import QuestionOption, QuestionSet


class QuestionSetIn(Schema):
    title: str = Field(min_length=10, max_length=150)
    subject: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=500)
    visibility: int = Field(default=int(QuestionSetVisibility.DRAFT), ge=0, le=2)
    shuffle_questions: bool = False
    shuffle_options: bool = False
    base_points: int = Field(default=1000, ge=1)


class QuestionSetUpdateIn(Schema):
    title: str | None = Field(default=None, min_length=10, max_length=150)
    subject: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    visibility: int | None = Field(default=None, ge=0, le=2)
    shuffle_questions: bool | None = None
    shuffle_options: bool | None = None
    base_points: int | None = Field(default=None, ge=1)


class QuestionSetOut(ModelSchema):
    question_count: int = 0

    class Meta:
        model = QuestionSet
        fields = [
            "id",
            "title",
            "subject",
            "description",
            "visibility",
            "shuffle_questions",
            "shuffle_options",
            "base_points",
        ]


class OptionIn(Schema):
    label: str = Field(min_length=1, max_length=350)
    is_correct: bool = False


class QuestionIn(Schema):
    text: str = Field(min_length=3, max_length=500)
    question_type: int = Field(default=int(QuestionType.SINGLE_CHOICE), ge=1, le=3)
    time_limit_seconds: int = Field(default=20, ge=5, le=300)
    options: list[OptionIn]


class QuestionUpdateIn(Schema):
    text: str | None = Field(default=None, min_length=3, max_length=500)
    question_type: int | None = Field(default=None, ge=1, le=3)
    time_limit_seconds: int | None = Field(default=None, ge=5, le=300)
    options: list[OptionIn] | None = None


class OptionOut(ModelSchema):
    class Meta:
        model = QuestionOption
        fields = ["id", "idx", "label", "is_correct"]


class QuestionOut(Schema):
    id: int
    idx: int
    text: str
    question_type: int
    time_limit_seconds: int
    image_url: str | None = None
    options: list[OptionOut]


class QuestionSetDetailOut(Schema):
    id: int
    title: str
    subject: str
    description: str
    visibility: int
    shuffle_questions: bool
    shuffle_options: bool
    base_points: int
    questions: list[QuestionOut]


class QuestionOrderIn(Schema):
    question_ids: list[int]


class QuestionBulkIn(Schema):
    questions: list[QuestionIn] = Field(min_length=1)


class QuestionSetPage(Schema):
    items: list[QuestionSetOut]
    total: int
    page: int
    page_size: int


class PublicOptionOut(Schema):
    id: int
    idx: int
    label: str


class PublicQuestionOut(Schema):
    id: int
    idx: int
    text: str
    question_type: int
    time_limit_seconds: int
    image_url: str | None = None
    options: list[PublicOptionOut]


class PublicQuestionSetOut(Schema):
    id: int
    title: str
    subject: str
    description: str
    base_points: int
    questions: list[PublicQuestionOut]
