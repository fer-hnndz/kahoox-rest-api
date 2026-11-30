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
    GameStateOut,
    JoinIn,
    JoinOut,
    LeaderboardRow,
)
from ..services import calculate_result, question_started_at, save_answer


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
