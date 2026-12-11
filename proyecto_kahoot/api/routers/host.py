import secrets

from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import File, Router
from ninja.errors import HttpError
from ninja.files import UploadedFile

from restapi.custom_types import GameStatus, QuestionSetVisibility
from restapi.models import Game, Question, QuestionSet

from ..authentication import HostTokenAuth
from ..realtime import (
    broadcast_game,
    broadcast_host,
    correct_option_ids,
    host_game_state,
    leaderboard_payload,
    live_leaderboard,
    question_event_payload,
)
from ..schemas import (
    GameLeaderboardOut,
    GameOut,
    GamePage,
    GameResultsOut,
    HostGameStateOut,
    HostParticipantRow,
    QuestionBulkIn,
    QuestionIn,
    QuestionOrderIn,
    QuestionOut,
    QuestionResultOut,
    QuestionRevealOut,
    QuestionSetDetailOut,
    QuestionUpdateIn,
    QuestionSetIn,
    QuestionSetOut,
    QuestionSetPage,
    QuestionSetUpdateIn,
)
from ..state import game_state_store
from ..services import (
    build_leaderboard,
    bulk_replace_questions,
    create_question,
    delete_image_files,
    delete_question,
    duplicate_question,
    duplicate_question_set,
    export_game_csv,
    game_list_row,
    game_results,
    generate_game_code,
    owned_game,
    owned_question,
    owned_question_set,
    paginate_list,
    paginate_queryset,
    question_result,
    question_stats,
    reindex_questions,
    remove_question_image,
    serialize_question,
    serialize_question_set_detail,
    set_question_image,
    update_question as update_question_record,
)


host_router = Router(auth=HostTokenAuth(), tags=["host"])


@host_router.post("/question-sets", response=QuestionSetOut)
def create_question_set(request, payload: QuestionSetIn):
    return QuestionSet.objects.create(author=request.user, **payload.model_dump())


@host_router.get("/question-sets", response=QuestionSetPage)
def list_question_sets(
    request: HttpRequest,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
):
    question_sets = QuestionSet.objects.filter(author=request.user).annotate(
        question_count=Count("questions")
    )
    if q:
        question_sets = question_sets.filter(title__icontains=q)

    items, total, page, page_size = paginate_queryset(
        question_sets, page, page_size
    )
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@host_router.get("/question-sets/discover", response=QuestionSetPage)
def list_public_question_sets(
    request: HttpRequest,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
    sort: str = "-created_at",
    author: str | None = None,
):
    allowed_sort = {"created_at", "-created_at", "title", "-title"}
    if sort not in allowed_sort:
        raise HttpError(422, "Invalid sort field")

    question_sets = (
        QuestionSet.objects.filter(visibility=QuestionSetVisibility.PUBLIC)
        .select_related("author")
        .annotate(question_count=Count("questions"))
    )
    if q:
        question_sets = question_sets.filter(title__icontains=q)
    if author:
        question_sets = question_sets.filter(author__username=author)
    question_sets = question_sets.order_by(sort)

    items, total, page, page_size = paginate_queryset(
        question_sets, page, page_size
    )
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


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
    with transaction.atomic():
        delete_image_files(
            question_set.questions.exclude(image="").values_list("image", flat=True)
        )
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
    request, set_id: int, question_id: int, payload: QuestionUpdateIn
):
    question = owned_question(request, set_id, question_id)
    update_question_record(question, payload)
    return serialize_question(question)


@host_router.delete(
    "/question-sets/{set_id}/questions/{question_id}"
)
def remove_question(request, set_id: int, question_id: int):
    delete_question(owned_question(request, set_id, question_id))
    return HttpResponse(status=204)


@host_router.post(
    "/question-sets/{set_id}/questions/{question_id}/image",
    response=QuestionOut,
)
def upload_question_image(
    request, set_id: int, question_id: int, image: File[UploadedFile]
):
    question = owned_question(request, set_id, question_id)
    set_question_image(question, image)
    return serialize_question(question)


@host_router.delete(
    "/question-sets/{set_id}/questions/{question_id}/image",
    response=QuestionOut,
)
def delete_question_image(request, set_id: int, question_id: int):
    question = owned_question(request, set_id, question_id)
    remove_question_image(question)
    return serialize_question(question)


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


@host_router.get("/games", response=GamePage)
def list_games(
    request,
    status: int | None = None,
    set_id: int | None = None,
    page: int = 1,
    page_size: int = 20,
):
    games = (
        Game.objects.filter(host=request.user)
        .select_related("question_set")
        .annotate(
            question_count=Count("question_set__questions", distinct=True),
            participant_count=Count("participants", distinct=True),
            answer_count=Count("participants__answers", distinct=True),
            correct_answer_count=Count(
                "participants__answers",
                filter=Q(participants__answers__is_correct=True),
                distinct=True,
            ),
        )
        # Meta.ordering is ignored once the query has aggregates.
        .order_by("-created_at", "-id")
    )
    if status is not None:
        games = games.filter(status=status)
    if set_id is not None:
        games = games.filter(question_set_id=set_id)

    items, total, page, page_size = paginate_queryset(games, page, page_size)
    return {
        "items": [game_list_row(game) for game in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def _broadcast_question_opened(game, state):
    question = get_object_or_404(Question, pk=state.current_question_id)
    broadcast_game(
        game.code,
        "question_opened",
        question_event_payload(question, state, include_correct=True),
        question_event_payload(question, state, include_correct=False),
    )


@host_router.get("/games/{game_code}", response=HostGameStateOut)
def get_host_game(request, game_code: str):
    return host_game_state(owned_game(request, game_code))


@host_router.post("/games/{game_code}/next", response=HostGameStateOut)
def next_question(request, game_code: str):
    game = owned_game(request, game_code)
    if game.status != GameStatus.RUNNING:
        raise HttpError(409, "Game is not running")

    state = game_state_store.ensure(game)
    next_index = 0 if state.current_index is None else state.current_index + 1
    if next_index >= len(state.question_order):
        raise HttpError(409, "There are no more questions")

    game_state_store.set_previous_ranks(
        game.code, build_leaderboard(game, active_only=True)
    )
    state = game_state_store.open_question(game, next_index)
    _broadcast_question_opened(game, state)
    return host_game_state(game)


@host_router.post(
    "/games/{game_code}/questions/{question_id}/open",
    response=HostGameStateOut,
)
def open_question(request, game_code: str, question_id: int):
    game = owned_game(request, game_code)
    if game.status != GameStatus.RUNNING:
        raise HttpError(409, "Game is not running")

    state = game_state_store.ensure(game)
    if question_id not in state.question_order:
        raise HttpError(404, "Question is not part of this game")

    game_state_store.set_previous_ranks(
        game.code, build_leaderboard(game, active_only=True)
    )
    state = game_state_store.open_question(
        game, state.question_order.index(question_id)
    )
    _broadcast_question_opened(game, state)
    return host_game_state(game)


@host_router.post(
    "/games/{game_code}/questions/{question_id}/close",
    response=HostGameStateOut,
)
def close_question(request, game_code: str, question_id: int):
    game = owned_game(request, game_code)
    state = game_state_store.ensure(game)
    if state.current_question_id != question_id:
        raise HttpError(409, "That question is not open")

    question = get_object_or_404(
        Question, pk=question_id, question_set=game.question_set
    )
    state = game_state_store.close(game.code)
    broadcast_game(
        game.code,
        "question_closed",
        {"state": state.snapshot()},
    )
    broadcast_host(
        game.code,
        "question_stats",
        question_stats(game, question),
    )
    broadcast_game(
        game.code,
        "leaderboard_updated",
        leaderboard_payload(game),
    )
    return host_game_state(game)


@host_router.post(
    "/games/{game_code}/questions/{question_id}/reveal",
    response=QuestionRevealOut,
)
def reveal_question(request, game_code: str, question_id: int):
    game = owned_game(request, game_code)
    state = game_state_store.ensure(game)
    if state.current_question_id != question_id:
        raise HttpError(409, "That question is not open")

    question = get_object_or_404(
        Question, pk=question_id, question_set=game.question_set
    )
    state = game_state_store.reveal(game.code)
    correct_ids = correct_option_ids(question)
    rows = live_leaderboard(game)

    broadcast_host(
        game.code,
        "question_stats",
        question_stats(game, question),
    )
    broadcast_game(
        game.code,
        "question_revealed",
        {
            "state": state.snapshot(),
            "question_id": question.id,
            "correct_option_ids": correct_ids,
            "leaderboard": rows,
        },
    )
    broadcast_game(
        game.code,
        "leaderboard_updated",
        {"leaderboard": rows},
    )
    return {
        "question_id": question.id,
        "correct_option_ids": correct_ids,
        "leaderboard": rows,
    }


@host_router.get(
    "/games/{game_code}/participants", response=list[HostParticipantRow]
)
def list_game_participants(request, game_code: str):
    game = owned_game(request, game_code)
    state = game_state_store.ensure(game)
    return build_leaderboard(
        game,
        previous_ranks=state.previous_ranks,
        active_only=True,
    )


@host_router.get(
    "/games/{game_code}/leaderboard", response=GameLeaderboardOut
)
def host_leaderboard(
    request, game_code: str, page: int = 1, page_size: int = 20
):
    game = owned_game(request, game_code)
    state = game_state_store.ensure(game)
    items, total, page, page_size = paginate_list(
        build_leaderboard(
            game,
            previous_ranks=state.previous_ranks,
            active_only=True,
        ),
        page,
        page_size,
    )
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@host_router.get(
    "/games/{game_code}/questions/{question_id}/results",
    response=QuestionResultOut,
)
def host_question_results(request, game_code: str, question_id: int):
    game = owned_game(request, game_code)
    if game.question_order and question_id not in game.question_order:
        raise HttpError(404, "Question is not part of this game")
    question = get_object_or_404(
        Question, pk=question_id, question_set=game.question_set
    )
    return question_result(game, question)


@host_router.get("/games/{game_code}/results", response=GameResultsOut)
def host_game_results(request, game_code: str):
    return game_results(owned_game(request, game_code))


@host_router.post("/games/{game_code}/close", response=GameOut)
def close_game(request, game_code: str):
    game = owned_game(request, game_code)
    if game.status == GameStatus.FINISHED:
        raise HttpError(409, "Game is already finished")

    now = timezone.now()
    game.status = GameStatus.FINISHED
    game.finished_at = now
    game.cancelled_at = now
    game.save(update_fields=["status", "finished_at", "cancelled_at"])

    game_state_store.ensure(game)
    state = game_state_store.finish(game.code, cancelled=True)
    broadcast_game(
        game.code,
        "game_finished",
        {
            "state": state.snapshot(),
            "cancelled_at": now.isoformat(),
        },
    )
    return game


@host_router.delete("/games/{game_code}")
def delete_game(request, game_code: str):
    game = owned_game(request, game_code)
    game_state_store.delete(game.code)
    game.delete()
    return HttpResponse(status=204)


@host_router.get("/games/{game_code}/export.csv")
def export_game_results(request, game_code: str):
    game = owned_game(request, game_code)
    response = HttpResponse(
        export_game_csv(game), content_type="text/csv"
    )
    response["Content-Disposition"] = (
        f'attachment; filename="game-{game.code}.csv"'
    )
    return response


@host_router.post("/games", response=GameOut)
def create_game(request, set_id: int):
    question_set = owned_question_set(request, set_id)
    game = Game.objects.create(
        code=generate_game_code(),
        host=request.user,
        question_set=question_set,
        shuffle_questions=question_set.shuffle_questions,
        shuffle_options=question_set.shuffle_options,
        base_points=question_set.base_points,
    )
    game_state_store.ensure(game)
    return game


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

    state = game_state_store.start(game, order)
    broadcast_game(
        game.code, "game_started", {"state": state.snapshot()}
    )
    _broadcast_question_opened(game, state)
    return game


@host_router.post("/games/{game_code}/finish", response=GameOut)
def finish_game(request, game_code: str):
    game = owned_game(request, game_code)
    if game.status != GameStatus.RUNNING:
        raise HttpError(409, "Only running games can be finished")

    game.status = GameStatus.FINISHED
    game.finished_at = timezone.now()
    game.cancelled_at = None
    game.save(update_fields=["status", "finished_at", "cancelled_at"])

    game_state_store.ensure(game)
    state = game_state_store.finish(game.code)
    broadcast_game(
        game.code,
        "game_finished",
        {
            "state": state.snapshot(),
            "cancelled_at": None,
        },
    )
    return game
