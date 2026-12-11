from django.db import transaction
from django.utils import timezone

from restapi.models import GameAnswer

from .games import build_leaderboard


def touch_participant(participant):
    participant.last_seen_at = timezone.now()
    participant.save(update_fields=["last_seen_at"])


def participant_stats(participant):
    row = next(
        row
        for row in build_leaderboard(participant.game)
        if row["id"] == participant.id
    )
    correct_count = participant.answers.filter(is_correct=True).count()
    return {
        "participant_id": participant.id,
        "nickname": participant.nickname,
        "avatar_color": participant.avatar_color,
        "score": participant.score,
        "streak": participant.streak,
        "rank": row["rank"],
        "correct_count": correct_count,
        "answered_count": row["answered_count"],
        "accuracy": row["accuracy"],
    }


def calculate_result(options, selected_ids, game, question, server_elapsed_ms, streak):
    """Return (is_correct, points_awarded, streak_after)."""
    correct_ids = {option.id for option in options if option.is_correct}
    is_correct = selected_ids == correct_ids

    if is_correct:
        streak_after = streak + 1
        # Full base_points for an instant answer, half at the deadline.
        limit_ms = max(1, question.time_limit_seconds * 1000)
        elapsed_ratio = min(1.0, max(0.0, server_elapsed_ms / limit_ms))
        points = round(game.base_points * (1 - 0.5 * elapsed_ratio))
    else:
        streak_after = 0
        points = 0

    return is_correct, points, streak_after


def save_answer(
    participant, question, selected_ids, elapsed_ms, is_correct, points, streak_after
):
    with transaction.atomic():
        answer = GameAnswer.objects.create(
            participant=participant,
            question=question,
            elapsed_ms=elapsed_ms,
            is_correct=is_correct,
            points_awarded=points,
            streak_after=streak_after,
        )
        answer.selected_options.set(selected_ids)
        participant.score += points
        participant.streak = streak_after
        participant.save(update_fields=["score", "streak"])
    return answer
