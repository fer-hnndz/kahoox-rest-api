import secrets

from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from ninja import Router
from ninja.errors import HttpError

from restapi.custom_types import GameStatus, QuestionSetVisibility
from restapi.models import Game, QuestionSet

from ..authentication import HostTokenAuth
from ..schemas import (
    GameOut,
    QuestionBulkIn,
    QuestionIn,
    QuestionOrderIn,
    QuestionOut,
    QuestionSetDetailOut,
    QuestionSetIn,
    QuestionSetOut,
    QuestionSetUpdateIn,
)
from ..services import (
    bulk_replace_questions,
    create_question,
    delete_question,
    duplicate_question,
    duplicate_question_set,
    ensure_questions_editable,
    generate_game_code,
    owned_game,
    owned_question,
    owned_question_set,
    reindex_questions,
    serialize_question,
    serialize_question_set_detail,
    update_question as update_question_record,
)


host_router = Router(auth=HostTokenAuth(), tags=["host"])


@host_router.post("/question-sets", response=QuestionSetOut)
def create_question_set(request, payload: QuestionSetIn):
    return QuestionSet.objects.create(author=request.user, **payload.model_dump())


@host_router.get("/question-sets", response=list[QuestionSetOut])
def list_question_sets(request: HttpRequest):
    return QuestionSet.objects.filter(author=request.user)


@host_router.get("/question-sets/discover", response=list[QuestionSetOut])
def list_public_question_sets(request: HttpRequest):
    return QuestionSet.objects.filter(visibility=QuestionSetVisibility.PUBLIC)


@host_router.get("/question-sets/{set_id}", response=QuestionSetDetailOut)
def get_question_set(request, set_id: int):
    return serialize_question_set_detail(owned_question_set(request, set_id))


@host_router.patch("/question-sets/{set_id}", response=QuestionSetOut)
def update_question_set(request, set_id: int, payload: QuestionSetUpdateIn):
    question_set = owned_question_set(request, set_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(question_set, field, value)
    question_set.save()
    return question_set


@host_router.delete("/question-sets/{set_id}")
def delete_question_set(request, set_id: int):
    question_set = owned_question_set(request, set_id)
    if question_set.games.exists():
        raise HttpError(409, "Cannot delete a set that has games")
    question_set.delete()
    return HttpResponse(status=204)


@host_router.post("/question-sets/{set_id}/questions", response=QuestionOut)
def add_question(request, set_id: int, payload: QuestionIn):
    question_set = owned_question_set(request, set_id)
    question = create_question(
        question_set, payload, question_set.questions.count()
    )
    return serialize_question(question)


@host_router.put(
    "/question-sets/{set_id}/questions/order", response=list[QuestionOut]
)
def reorder_questions(request, set_id: int, payload: QuestionOrderIn):
    question_set = owned_question_set(request, set_id)
    ensure_questions_editable(question_set)
    reindex_questions(question_set, payload.question_ids)
    return [
        serialize_question(question)
        for question in question_set.questions.all()
    ]


@host_router.put(
    "/question-sets/{set_id}/questions", response=list[QuestionOut]
)
def replace_questions(request, set_id: int, payload: QuestionBulkIn):
    question_set = owned_question_set(request, set_id)
    questions = bulk_replace_questions(question_set, payload.questions)
    return [serialize_question(question) for question in questions]


@host_router.patch(
    "/question-sets/{set_id}/questions/{question_id}", response=QuestionOut
)
def update_question(
    request, set_id: int, question_id: int, payload: QuestionIn
):
    question = owned_question(request, set_id, question_id)
    ensure_questions_editable(question.question_set)
    update_question_record(question, payload)
    return serialize_question(question)


@host_router.delete(
    "/question-sets/{set_id}/questions/{question_id}"
)
def remove_question(request, set_id: int, question_id: int):
    delete_question(owned_question(request, set_id, question_id))
    return HttpResponse(status=204)


@host_router.post(
    "/question-sets/{set_id}/questions/{question_id}/duplicate",
    response=QuestionOut,
)
def duplicate_existing_question(request, set_id: int, question_id: int):
    question = owned_question(request, set_id, question_id)
    return serialize_question(duplicate_question(question))


@host_router.post(
    "/question-sets/{set_id}/duplicate", response=QuestionSetDetailOut
)
def duplicate_existing_question_set(request, set_id: int):
    question_set = duplicate_question_set(owned_question_set(request, set_id))
    return serialize_question_set_detail(question_set)


@host_router.post(
    "/question-sets/{set_id}/publish", response=QuestionSetOut
)
def publish_question_set(request, set_id: int):
    question_set = owned_question_set(request, set_id)
    question_set.visibility = QuestionSetVisibility.PUBLIC
    question_set.save(update_fields=["visibility"])
    return question_set


@host_router.post(
    "/question-sets/{set_id}/unpublish", response=QuestionSetOut
)
def unpublish_question_set(request, set_id: int):
    question_set = owned_question_set(request, set_id)
    question_set.visibility = QuestionSetVisibility.DRAFT
    question_set.save(update_fields=["visibility"])
    return question_set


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
