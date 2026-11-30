import secrets
import string
from datetime import timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import ModelSchema, NinjaAPI, Router, Schema
from ninja.errors import HttpError
from ninja.security import HttpBearer, django_auth
from pydantic import Field
from scalar_ninja import ScalarViewer

from restapi.custom_types import GameStatus, QuestionSetVisibility, QuestionType
from restapi.guest_auth import create_guest, participant_for_token
from restapi.models import (
    Game,
    GameAnswer,
    GameParticipant,
    Question,
    QuestionOption,
    QuestionSet,
)

api = NinjaAPI(
    title="Kahoox API",
    version="1.0.0",
    description="API for building quizzes and running live games.",
    docs=ScalarViewer(),
)


# ---------- Schemas ----------


class QuestionSetIn(Schema):
    title: str = Field(min_length=10, max_length=150)
    visibility: int = Field(default=int(QuestionSetVisibility.DRAFT), ge=0, le=2)
    shuffle_questions: bool = False
    shuffle_options: bool = False
    base_points: int = Field(default=100, ge=1)


class QuestionSetUpdateIn(Schema):
    title: str | None = Field(default=None, min_length=10, max_length=150)
    visibility: int | None = Field(default=None, ge=0, le=2)
    shuffle_questions: bool | None = None
    shuffle_options: bool | None = None
    base_points: int | None = Field(default=None, ge=1)


class QuestionSetOut(ModelSchema):
    class Meta:
        model = QuestionSet
        fields = [
            "id",
            "title",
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
    options: list[OptionOut]


class QuestionSetDetailOut(Schema):
    id: int
    title: str
    visibility: int
    base_points: int
    questions: list[QuestionOut]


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


class GameStateOut(Schema):
    status: int
    current_index: int | None
    current_question_id: int | None
    question_count: int
    answered_count: int
    score: int
    streak: int


# ---------- Helpers ----------


def owned_question_set(request, set_id):
    return get_object_or_404(QuestionSet, pk=set_id, author=request.user)


def owned_game(request, game_code):
    return get_object_or_404(Game, code=game_code, host=request.user)


def serialize_question(question):
    return {
        "id": question.id,
        "idx": question.idx,
        "text": question.text,
        "question_type": question.question_type,
        "time_limit_seconds": question.time_limit_seconds,
        "options": [OptionOut.from_orm(option) for option in question.options.all()],
    }


def generate_game_code():
    alphabet = string.ascii_uppercase + string.digits
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        if not Game.objects.filter(code=code).exists():
            return code


def resolve_participant(game, request):
    try:
        return participant_for_token(game, request.auth)
    except GameParticipant.DoesNotExist:
        raise HttpError(401, "Invalid guest token")


class GuestToken(HttpBearer):
    """Bearer token generated server-side at join; scoped to one game."""

    def authenticate(self, request, token):
        return token


def question_started_at(game, question_id):
    """Schedule-based server clock: started_at + time limits of prior questions."""
    order = game.question_order
    index = order.index(question_id)
    previous = Question.objects.filter(id__in=order[:index]).values_list(
        "time_limit_seconds", flat=True
    )
    return game.started_at + timedelta(seconds=sum(previous))


# ---------- Host routes ----------


host_router = Router(auth=django_auth, tags=["host"])


@host_router.post("/question-sets", response=QuestionSetOut)
def create_question_set(request, payload: QuestionSetIn):
    return QuestionSet.objects.create(author=request.user, **payload.model_dump())


@host_router.get("/question-sets", response=list[QuestionSetOut])
def list_question_sets(request):
    return QuestionSet.objects.filter(author=request.user)


@host_router.get("/question-sets/{set_id}", response=QuestionSetDetailOut)
def get_question_set(request, set_id: int):
    question_set = owned_question_set(request, set_id)
    return {
        "id": question_set.id,
        "title": question_set.title,
        "visibility": question_set.visibility,
        "base_points": question_set.base_points,
        "questions": [
            serialize_question(question)
            for question in question_set.questions.prefetch_related("options")
        ],
    }


@host_router.patch("/question-sets/{set_id}", response=QuestionSetOut)
def update_question_set(request, set_id: int, payload: QuestionSetUpdateIn):
    question_set = owned_question_set(request, set_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(question_set, field, value)
    question_set.save()
    return question_set


@host_router.post("/question-sets/{set_id}/questions", response=QuestionOut)
def add_question(request, set_id: int, payload: QuestionIn):
    question_set = owned_question_set(request, set_id)
    if not 2 <= len(payload.options) <= 6:
        raise HttpError(422, "A question needs between 2 and 6 options")
    if not any(option.is_correct for option in payload.options):
        raise HttpError(422, "At least one option must be correct")

    index = question_set.questions.count()
    with transaction.atomic():
        question = Question.objects.create(
            question_set=question_set,
            idx=index,
            text=payload.text,
            question_type=payload.question_type,
            time_limit_seconds=payload.time_limit_seconds,
        )
        QuestionOption.objects.bulk_create(
            [
                QuestionOption(
                    question=question,
                    idx=option_index,
                    label=option.label,
                    is_correct=option.is_correct,
                )
                for option_index, option in enumerate(payload.options)
            ]
        )
    return serialize_question(question)


@host_router.post("/games", response=GameOut)
def create_game(request, set_id: int):
    question_set = owned_question_set(request, set_id)
    return Game.objects.create(
        code=generate_game_code(),
        host=request.user,
        question_set=question_set,
        shuffle_questions=question_set.shuffle_questions,
        shuffle_options=question_set.shuffle_options,
        base_points=question_set.base_points,
    )


@host_router.post("/games/{game_code}/start", response=GameOut)
def start_game(request, game_code: str):
    game = owned_game(request, game_code)
    if game.status != GameStatus.LOBBY:
        raise HttpError(409, "Only games in the lobby can be started")

    order = list(game.question_set.questions.values_list("id", flat=True))
    if not order:
        raise HttpError(422, "The question set has no questions")
    if game.shuffle_questions:
        secrets.SystemRandom().shuffle(order)

    game.question_order = order
    game.status = GameStatus.RUNNING
    game.started_at = timezone.now()
    game.save(update_fields=["question_order", "status", "started_at"])
    return game


@host_router.post("/games/{game_code}/finish", response=GameOut)
def finish_game(request, game_code: str):
    game = owned_game(request, game_code)
    if game.status != GameStatus.RUNNING:
        raise HttpError(409, "Only running games can be finished")

    game.status = GameStatus.FINISHED
    game.finished_at = timezone.now()
    game.save(update_fields=["status", "finished_at"])
    return game


# ---------- Guest routes ----------


guest_router = Router(tags=["guest"])


@guest_router.post("/games/{game_code}/join", response=JoinOut)
def join_game(request, game_code: str, payload: JoinIn):
    game = get_object_or_404(Game, code=game_code)
    if game.status != GameStatus.LOBBY:
        raise HttpError(409, "This game is not accepting players")

    participant, token = create_guest(game, payload.nickname)
    return {
        "participant_id": participant.id,
        "nickname": participant.nickname,
        "token": token,
    }


@guest_router.post("/games/{game_code}/answers", response=AnswerOut, auth=GuestToken())
def submit_answer(request, game_code: str, payload: AnswerIn):
    game = get_object_or_404(Game, code=game_code)
    participant = resolve_participant(game, request)

    if game.status != GameStatus.RUNNING:
        raise HttpError(409, "This game is not running")
    if not game.started_at or payload.question_id not in game.question_order:
        raise HttpError(400, "That question is not part of this game")

    question = get_object_or_404(
        Question, pk=payload.question_id, question_set=game.question_set
    )
    options = list(question.options.all())
    selected_ids = set(payload.option_ids)
    if not selected_ids or not selected_ids <= {option.id for option in options}:
        raise HttpError(422, "Selected options do not belong to this question")

    started_at = question_started_at(game, question.id)
    deadline = started_at + timedelta(seconds=question.time_limit_seconds)
    now = timezone.now()
    if now > deadline:
        raise HttpError(408, "The answer window is closed")
    server_elapsed_ms = max(0, int((now - started_at).total_seconds() * 1000))

    existing = GameAnswer.objects.filter(
        participant=participant, question=question
    ).first()
    if existing:
        return {
            "is_correct": existing.is_correct,
            "points_awarded": existing.points_awarded,
            "streak_after": existing.streak_after,
            "score": participant.score,
        }

    correct_ids = {option.id for option in options if option.is_correct}
    is_correct = selected_ids == correct_ids
    if is_correct:
        streak = participant.streak + 1
        speed_ratio = max(
            0.0, 1 - server_elapsed_ms / (question.time_limit_seconds * 1000)
        )
        points = (
            game.base_points
            + int(game.base_points * 0.5 * speed_ratio)
            + min(streak - 1, 5) * 50
        )
    else:
        streak = 0
        points = 0

    with transaction.atomic():
        answer = GameAnswer.objects.create(
            participant=participant,
            question=question,
            elapsed_ms=server_elapsed_ms,
            is_correct=is_correct,
            points_awarded=points,
            streak_after=streak,
        )
        answer.selected_options.set(selected_ids)
        participant.score += points
        participant.streak = streak
        participant.save(update_fields=["score", "streak"])

    return {
        "is_correct": is_correct,
        "points_awarded": points,
        "streak_after": streak,
        "score": participant.score,
    }


@guest_router.get("/games/{game_code}/state", response=GameStateOut, auth=GuestToken())
def game_state(request, game_code: str):
    game = get_object_or_404(Game, code=game_code)
    participant = resolve_participant(game, request)
    order = game.question_order
    current_index = None
    if game.status == GameStatus.RUNNING and order:
        answered_ids = set(participant.answers.values_list("question_id", flat=True))
        current_index = next(
            (
                i
                for i, question_id in enumerate(order)
                if question_id not in answered_ids
            ),
            None,
        )

    return {
        "status": game.status,
        "current_index": current_index,
        "current_question_id": (
            order[current_index] if current_index is not None else None
        ),
        "question_count": len(order),
        "answered_count": participant.answers.count(),
        "score": participant.score,
        "streak": participant.streak,
    }


@guest_router.get(
    "/games/{game_code}/leaderboard",
    response=list[LeaderboardRow],
    auth=GuestToken(),
)
def leaderboard(request, game_code: str):
    game = get_object_or_404(Game, code=game_code)
    resolve_participant(game, request)
    return list(
        GameParticipant.objects.filter(game=game)
        .order_by("-score", "nickname")
        .values("id", "nickname", "score", "streak")
    )


api.add_router("/host/", host_router)
api.add_router("/guest/", guest_router)
