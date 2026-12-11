import csv
import io
import secrets
import string
from datetime import timedelta

from django.conf import settings
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from restapi.models import Game, GameAnswer, GameParticipant, Question


def connected_window():
    return timedelta(seconds=settings.GUEST_INACTIVE_SECONDS)


def owned_game(request, game_code):
    return get_object_or_404(Game, code=game_code, host=request.user)


def generate_game_code():
    alphabet = string.digits
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        if not Game.objects.filter(code=code).exists():
            return code


def question_started_at(game, question_id):
    """Schedule-based server clock: started_at + time limits of prior questions."""
    order = game.question_order
    index = order.index(question_id)
    previous = Question.objects.filter(id__in=order[:index]).values_list(
        "time_limit_seconds", flat=True
    )
    return game.started_at + timedelta(seconds=sum(previous))


def build_leaderboard(game, previous_ranks=None, active_only=False):
    participants = GameParticipant.objects.filter(game=game)
    if active_only:
        participants = participants.filter(abandoned_at__isnull=True)

    participants = list(
        participants.annotate(
            answered_count=Count("answers", distinct=True),
            correct_count=Count(
                "answers", filter=Q(answers__is_correct=True), distinct=True
            ),
        ).order_by("-score", "nickname")
    )

    previous_ranks = previous_ranks or {}
    now = timezone.now()
    rows = []
    rank = 0
    previous_score = None
    for index, participant in enumerate(participants, start=1):
        if participant.score != previous_score:
            rank = index
            previous_score = participant.score
        answered_count = participant.answered_count
        accuracy = (
            participant.correct_count / answered_count if answered_count else 0.0
        )
        rows.append(
            {
                "id": participant.id,
                "nickname": participant.nickname,
                "avatar_color": participant.avatar_color,
                "score": participant.score,
                "streak": participant.streak,
                "rank": rank,
                "previous_rank": previous_ranks.get(participant.id),
                "answered_count": answered_count,
                "accuracy": accuracy,
                "connected": participant.last_seen_at
                >= now - connected_window(),
            }
        )
    return rows


def game_list_row(game):
    question_count = getattr(
        game, "question_count", game.question_set.questions.count()
    )
    participant_count = getattr(
        game, "participant_count", game.participants.count()
    )
    answers = GameAnswer.objects.filter(participant__game=game)
    answer_count = getattr(game, "answer_count", None)
    if answer_count is None:
        answer_count = answers.count()
    correct_count = getattr(game, "correct_answer_count", None)
    if correct_count is None:
        correct_count = answers.filter(is_correct=True).count()
    return {
        "code": game.code,
        "status": game.status,
        "question_set_id": game.question_set_id,
        "question_set_title": game.question_set.title,
        "question_count": question_count,
        "participant_count": participant_count,
        "accuracy": correct_count / answer_count if answer_count else 0.0,
        "started_at": game.started_at,
        "finished_at": game.finished_at,
        "cancelled_at": game.cancelled_at,
    }


def question_stats(game, question):
    answers = GameAnswer.objects.filter(
        participant__game=game, question=question
    )
    return {
        "question_id": question.id,
        "answered_count": answers.count(),
        "participant_count": game.participants.filter(
            abandoned_at__isnull=True
        ).count(),
        "option_counts": [
            {
                "option_id": option.id,
                "label": option.label,
                "count": answers.filter(selected_options=option).count(),
                "is_correct": option.is_correct,
            }
            for option in question.options.all()
        ],
    }


def everyone_answered(game, question, now=None):
    """True when nobody who is still connected is missing an answer.

    Players inactive for longer than GUEST_INACTIVE_SECONDS do not hold the
    question open; at least one answer is required.
    """
    now = now or timezone.now()
    active = game.participants.filter(abandoned_at__isnull=True)
    answered_ids = GameAnswer.objects.filter(
        question=question, participant__in=active
    ).values("participant")
    if not answered_ids.exists():
        return False
    pending_connected = active.exclude(id__in=answered_ids).filter(
        last_seen_at__gte=now - connected_window()
    )
    return not pending_connected.exists()


def question_result(game, question):
    answers = GameAnswer.objects.filter(
        participant__game=game, question=question
    )
    total_answers = answers.count()
    correct_count = answers.filter(is_correct=True).count()
    average_elapsed_ms = (
        answers.aggregate(value=Avg("elapsed_ms"))["value"] or 0
    )

    options = []
    for option in question.options.all():
        options.append(
            {
                "option_id": option.id,
                "label": option.label,
                "count": answers.filter(selected_options=option).count(),
                "is_correct": option.is_correct,
            }
        )

    return {
        "question_id": question.id,
        "text": question.text,
        "total_answers": total_answers,
        "correct_count": correct_count,
        "accuracy": correct_count / total_answers if total_answers else 0.0,
        "average_elapsed_ms": float(average_elapsed_ms),
        "options": options,
    }


def game_results(game):
    question_ids = list(game.question_order) or list(
        game.question_set.questions.values_list("id", flat=True)
    )
    questions_by_id = {
        question.id: question
        for question in Question.objects.filter(
            id__in=question_ids
        ).prefetch_related("options")
    }
    questions = [
        question_result(game, questions_by_id[question_id])
        for question_id in question_ids
        if question_id in questions_by_id
    ]

    answers = GameAnswer.objects.filter(participant__game=game)
    total_answers = answers.count()
    correct_count = answers.filter(is_correct=True).count()

    return {
        "game_code": game.code,
        "question_set_title": game.question_set.title,
        "participant_count": game.participants.count(),
        "question_count": len(question_ids),
        "total_answers": total_answers,
        "accuracy": correct_count / total_answers if total_answers else 0.0,
        "leaderboard": build_leaderboard(game),
        "questions": questions,
    }


def export_game_csv(game):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["rank", "nickname", "score", "streak", "answered_count", "accuracy"]
    )
    for row in build_leaderboard(game):
        writer.writerow(
            [
                row["rank"],
                row["nickname"],
                row["score"],
                row["streak"],
                row["answered_count"],
                f"{row['accuracy']:.4f}",
            ]
        )
    return buffer.getvalue()
