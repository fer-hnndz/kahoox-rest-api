from datetime import timedelta

from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import Router
from ninja.errors import HttpError

from restapi.custom_types import GameStatus
from restapi.guest_auth import create_guest
from restapi.models import Game, GameAnswer, GameParticipant, Question

from ..authentication import GuestToken, resolve_participant
from ..schemas import (
    AnswerIn,
    AnswerOut,
    GamePublicOut,
    GameStateOut,
    GuestAnswerResultOut,
    GuestMeOut,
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
    question_started_at,
    save_answer,
)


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


@guest_router.post("/games/{game_code}/join", response=JoinOut)
def join_game(request, game_code: str, payload: JoinIn):
    game = get_object_or_404(Game, code=game_code)
    if game.status != GameStatus.LOBBY:
        raise HttpError(409, "This game is not accepting players")
    # SQLite's iexact only folds ASCII, so "LUCÍA" would not match "Lucía".
    wanted = payload.nickname.strip().casefold()
    taken = GameParticipant.objects.filter(game=game).values_list(
        "nickname", flat=True
    )
    if any(nickname.strip().casefold() == wanted for nickname in taken):
        raise HttpError(409, "Nickname is already taken in this game")

    participant, token = create_guest(
        game, payload.nickname, payload.avatar_color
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

    correct_option_ids = None
    if game.status == GameStatus.FINISHED:
        correct_option_ids = list(
            question.options.filter(is_correct=True).values_list("id", flat=True)
        )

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

    stats = participant_stats(participant)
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
        "rank": stats["rank"],
        "participant_count": game.participants.count(),
    }


@guest_router.get(
    "/games/{game_code}/me", response=GuestMeOut, auth=GuestToken()
)
def guest_me(request, game_code: str):
    game = get_object_or_404(Game, code=game_code)
    participant = resolve_participant(game, request)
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
    return participant_stats(participant)


@guest_router.post(
    "/games/{game_code}/leave", response=OkOut, auth=GuestToken()
)
def leave_game(request, game_code: str):
    game = get_object_or_404(Game, code=game_code)
    participant = resolve_participant(game, request)
    if game.status != GameStatus.LOBBY:
        raise HttpError(409, "You can only leave a game in the lobby")
    participant.delete()
    return {"ok": True}


@guest_router.get(
    "/games/{game_code}/participants",
    response=list[LeaderboardRow],
    auth=GuestToken(),
)
def list_participants(request, game_code: str):
    game = get_object_or_404(Game, code=game_code)
    resolve_participant(game, request)
    return build_leaderboard(game)


@guest_router.get(
    "/games/{game_code}/leaderboard",
    response=LeaderboardPage,
    auth=GuestToken(),
)
def leaderboard(
    request, game_code: str, page: int = 1, page_size: int = 20
):
    game = get_object_or_404(Game, code=game_code)
    resolve_participant(game, request)
    items, total, page, page_size = paginate_list(
        build_leaderboard(game), page, page_size
    )
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
    }
