import secrets

from django.db import transaction
from django.utils import timezone
from ninja import Router
from ninja.errors import HttpError
from ninja.security import django_auth
from django.http import HttpRequest

from restapi.custom_types import GameStatus, QuestionSetVisibility
from restapi.models import Game, Question, QuestionOption, QuestionSet

from ..schemas import (
    GameOut,
    QuestionIn,
    QuestionOut,
    QuestionSetDetailOut,
    QuestionSetIn,
    QuestionSetOut,
    QuestionSetUpdateIn,
)
from ..services import (
    generate_game_code,
    owned_game,
    owned_question_set,
    serialize_question,
)

host_router = Router(auth=django_auth, tags=["host"])


@host_router.post("/question-sets", response=QuestionSetOut)
def create_question_set(request, payload: QuestionSetIn):
    return QuestionSet.objects.create(author=request.user, **payload.model_dump())


@host_router.get("/question-sets", response=list[QuestionSetOut])
def list_question_sets(request: HttpRequest):
    print("Filtering by", request.user)
    return QuestionSet.objects.filter(author=request.user)


@host_router.get("/question-sets/discover", response=list[QuestionOut])
def list_public_question_sets(request: HttpRequest):
    return QuestionSet.objects.filter(visibility=QuestionSetVisibility.PUBLIC)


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
