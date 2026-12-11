from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import Router
from ninja.errors import HttpError

from restapi.custom_types import GameStatus
from restapi.guest_auth import create_guest
from restapi.models import Game, GameAnswer, GameParticipant, Question

from ..authentication import GuestToken, resolve_participant
from ..realtime import (
    broadcast_game,
    broadcast_host,
    guest_question_payload,
    leaderboard_payload,
    reveal_if_everyone_answered,
)
from ..schemas import (
    AnswerIn,
    AnswerOut,
    GamePublicOut,
    GameStateOut,
    GuestAnswerResultOut,
    GuestMeOut,
    GuestQuestionOut,
    GuestSummaryOut,
    JoinIn,
    JoinOut,
    LeaderboardPage,
    LeaderboardRow,
    OkOut,
)
from ..services import (
    build_leaderboard,
    calculate_result,
    paginate_list,
    participant_stats,
    question_stats,
    save_answer,
    touch_participant,
)
from ..state import game_state_store


guest_router = Router(tags=["guest"])


@guest_router.get("/games/{game_code}", response=GamePublicOut)
def game_info(request, game_code: str):
    game = get_object_or_404(Game, code=game_code)
    return {
        "code": game.code,
        "title": game.question_set.title,
        "status": game.status,
        "question_count": game.question_set.questions.count(),
        "can_join": game.status == GameStatus.LOBBY,
    }


@guest_router.get(
    "/games/{game_code}/questions/current",
    response=GuestQuestionOut,
    auth=GuestToken(),
)
def current_question(request, game_code: str):
    game = get_object_or_404(Game, code=game_code)
    resolve_participant(game, request)
    state = game_state_store.ensure(game)
    if state.current_question_id is None:
        raise HttpError(404, "There is no open question")

    question = get_object_or_404(
        Question,
        pk=state.current_question_id,
        question_set=game.question_set,
    )
    return guest_question_payload(question, state)


@guest_router.get(
    "/games/{game_code}/questions/{question_id}",
    response=GuestQuestionOut,
    auth=GuestToken(),
)
def question_by_id(request, game_code: str, question_id: int):
    game = get_object_or_404(Game, code=game_code)
    resolve_participant(game, request)
    state = game_state_store.ensure(game)
    if question_id not in state.question_order:
        raise HttpError(404, "Question is not part of this game")
    if (
        game.status != GameStatus.FINISHED
        and question_id != state.current_question_id
    ):
        raise HttpError(409, "That question is not open")

    question = get_object_or_404(
        Question, pk=question_id, question_set=game.question_set
    )
    index = state.question_order.index(question_id)
    return guest_question_payload(question, state, index=index)


@guest_router.post("/games/{game_code}/join", response=JoinOut)
def join_game(request, game_code: str, payload: JoinIn):
    game = get_object_or_404(Game, code=game_code)
    if game.status != GameStatus.LOBBY:
        raise HttpError(409, "This game is not accepting players")

    nickname = payload.nickname.strip()
    if not nickname:
        raise HttpError(422, "Nickname cannot be empty")
    # SQLite's iexact only folds ASCII, so "LUCÍA" would not match "Lucía".
    wanted = nickname.casefold()
    taken = GameParticipant.objects.filter(game=game).values_list(
        "nickname", flat=True
    )
    if any(existing.strip().casefold() == wanted for existing in taken):
        raise HttpError(409, "Nickname is already taken in this game")

    participant, token = create_guest(
        game, nickname, payload.avatar_color
    )
    broadcast_game(
        game.code,
        "participant_joined",
        {
            "participant": {
                "id": participant.id,
                "nickname": participant.nickname,
                "avatar_color": participant.avatar_color,
            },
            "participant_count": game.participants.count(),
        },
    )
    return {
        "participant_id": participant.id,
        "nickname": participant.nickname,
        "avatar_color": participant.avatar_color,
        "token": token,
        "game_title": game.question_set.title,
        "question_count": game.question_set.questions.count(),
        "status": game.status,
    }


@guest_router.post("/games/{game_code}/answers", response=AnswerOut, auth=GuestToken())
def submit_answer(request, game_code: str, payload: AnswerIn):
    game = get_object_or_404(Game, code=game_code)
    participant = resolve_participant(game, request)

    if participant.abandoned_at is not None:
        raise HttpError(409, "Participant left the game")
    if game.status != GameStatus.RUNNING:
        raise HttpError(409, "This game is not running")

    state = game_state_store.ensure(game)
    if (
        state.phase != "question"
        or state.current_question_id != payload.question_id
    ):
        raise HttpError(409, "That question is not open")

    question = get_object_or_404(
        Question, pk=payload.question_id, question_set=game.question_set
    )
    options = list(question.options.all())
    selected_ids = set(payload.option_ids)
    if not selected_ids or not selected_ids <= {option.id for option in options}:
        raise HttpError(422, "Selected options do not belong to this question")

    now = timezone.now()
    if state.deadline is not None and now > state.deadline:
        raise HttpError(408, "The answer window is closed")
    started_at = state.question_started_at or now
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

    is_correct, points, streak_after = calculate_result(
        options, selected_ids, game, question, server_elapsed_ms, participant.streak
    )
    save_answer(
        participant,
        question,
        selected_ids,
        server_elapsed_ms,
        is_correct,
        points,
        streak_after,
    )
    touch_participant(participant)
    broadcast_host(
        game.code,
        "question_stats",
        question_stats(game, question),
    )
    if reveal_if_everyone_answered(game, question) is None:
        broadcast_game(
            game.code,
            "leaderboard_updated",
            leaderboard_payload(game),
        )

    return {
        "is_correct": is_correct,
        "points_awarded": points,
        "streak_after": streak_after,
        "score": participant.score,
    }


@guest_router.get(
    "/games/{game_code}/answers/{question_id}",
    response=GuestAnswerResultOut,
    auth=GuestToken(),
)
def answer_result(request, game_code: str, question_id: int):
    game = get_object_or_404(Game, code=game_code)
    participant = resolve_participant(game, request)
    question = get_object_or_404(
        Question, pk=question_id, question_set=game.question_set
    )
    answer = GameAnswer.objects.filter(
        participant=participant, question=question
    ).first()
    if answer is None:
        raise HttpError(404, "Answer not found")

    state = game_state_store.ensure(game)
    correct_option_ids = None
    if state.revealed or game.status == GameStatus.FINISHED:
        correct_option_ids = list(
            question.options.filter(is_correct=True).values_list("id", flat=True)
        )
    touch_participant(participant)

    return {
        "question_id": question.id,
        "is_correct": answer.is_correct,
        "points_awarded": answer.points_awarded,
        "streak_after": answer.streak_after,
        "score": participant.score,
        "elapsed_ms": answer.elapsed_ms,
        "answered_at": answer.created_at,
        "correct_option_ids": correct_option_ids,
    }


@guest_router.get("/games/{game_code}/state", response=GameStateOut, auth=GuestToken())
def game_state(request, game_code: str):
    game = get_object_or_404(Game, code=game_code)
    participant = resolve_participant(game, request)
    state = game_state_store.ensure(game)
    touch_participant(participant)

    is_answered_current = bool(
        state.current_question_id
        and participant.answers.filter(
            question_id=state.current_question_id
        ).exists()
    )
    now = timezone.now()
    can_answer = (
        participant.abandoned_at is None
        and state.phase == "question"
        and state.deadline is not None
        and now <= state.deadline
        and not is_answered_current
    )

    stats = participant_stats(participant)
    return {
        **state.snapshot(),
        "status": game.status,
        "answered_count": participant.answers.count(),
        "score": participant.score,
        "streak": participant.streak,
        "rank": stats["rank"],
        "participant_count": game.participants.filter(
            abandoned_at__isnull=True
        ).count(),
        "is_answered_current": is_answered_current,
        "can_answer": can_answer,
    }


@guest_router.get(
    "/games/{game_code}/me", response=GuestMeOut, auth=GuestToken()
)
def guest_me(request, game_code: str):
    game = get_object_or_404(Game, code=game_code)
    participant = resolve_participant(game, request)
    touch_participant(participant)
    stats = participant_stats(participant)
    return {
        "participant_id": stats["participant_id"],
        "nickname": stats["nickname"],
        "avatar_color": stats["avatar_color"],
        "score": stats["score"],
        "streak": stats["streak"],
        "rank": stats["rank"],
        "answered_count": stats["answered_count"],
    }


@guest_router.get(
    "/games/{game_code}/summary", response=GuestSummaryOut, auth=GuestToken()
)
def guest_summary(request, game_code: str):
    game = get_object_or_404(Game, code=game_code)
    participant = resolve_participant(game, request)
    touch_participant(participant)
    return participant_stats(participant)


@guest_router.post(
    "/games/{game_code}/leave", response=OkOut, auth=GuestToken()
)
def leave_game(request, game_code: str):
    game = get_object_or_404(Game, code=game_code)
    participant = resolve_participant(game, request)

    if game.status == GameStatus.FINISHED:
        raise HttpError(409, "The game is already finished")

    participant_id = participant.id
    if game.status == GameStatus.RUNNING and participant.answers.exists():
        participant.abandoned_at = timezone.now()
        participant.save(update_fields=["abandoned_at"])
    else:
        participant.delete()

    broadcast_game(
        game.code,
        "participant_left",
        {
            "participant_id": participant_id,
            "participant_count": game.participants.filter(
                abandoned_at__isnull=True
            ).count(),
        },
    )
    # Whoever is left may now have all answered the open question.
    state = game_state_store.get(game.code)
    if state is not None and state.phase == "question":
        question = Question.objects.filter(pk=state.current_question_id).first()
        if question is not None:
            reveal_if_everyone_answered(game, question)
    return {"ok": True}


@guest_router.get(
    "/games/{game_code}/participants",
    response=list[LeaderboardRow],
    auth=GuestToken(),
)
def list_participants(request, game_code: str):
    game = get_object_or_404(Game, code=game_code)
    participant = resolve_participant(game, request)
    touch_participant(participant)
    state = game_state_store.ensure(game)
    return build_leaderboard(
        game,
        previous_ranks=state.previous_ranks,
        active_only=True,
    )


@guest_router.get(
    "/games/{game_code}/leaderboard",
    response=LeaderboardPage,
    auth=GuestToken(),
)
def leaderboard(
    request, game_code: str, page: int = 1, page_size: int = 20
):
    game = get_object_or_404(Game, code=game_code)
    participant = resolve_participant(game, request)
    touch_participant(participant)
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
