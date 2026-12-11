from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from restapi.models import Question

from .services import (
    build_leaderboard,
    participant_stats,
    question_stats,
)
from .services.question_images import image_url
from .state import game_state_store


def host_group(game_code):
    return f"game_{game_code}_host"


def guest_group(game_code):
    return f"game_{game_code}_guest"


def _send(group, event, data):
    channel_layer = get_channel_layer()
    if channel_layer is None:
        return
    async_to_sync(channel_layer.group_send)(
        group,
        {"type": "game.event", "event": event, "data": data},
    )


def broadcast_game(game_code, event, host_data, guest_data=None):
    if guest_data is None:
        guest_data = host_data
    _send(host_group(game_code), event, host_data)
    _send(guest_group(game_code), event, guest_data)


def broadcast_host(game_code, event, data):
    _send(host_group(game_code), event, data)


def question_payload(question, include_correct):
    options = []
    for option in question.options.all():
        payload = {
            "id": option.id,
            "idx": option.idx,
            "label": option.label,
        }
        if include_correct:
            payload["is_correct"] = option.is_correct
        options.append(payload)

    return {
        "id": question.id,
        "idx": question.idx,
        "text": question.text,
        "question_type": question.question_type,
        "time_limit_seconds": question.time_limit_seconds,
        "image_url": image_url(question),
        "options": options,
    }


def _state_question_payload(question, state, include_correct):
    return {
        **question_payload(question, include_correct=include_correct),
        "index": state.current_index,
        "question_started_at": (
            state.question_started_at.isoformat()
            if state.question_started_at
            else None
        ),
        "deadline": state.deadline.isoformat() if state.deadline else None,
    }


def guest_question_payload(question, state, index=None):
    payload = _state_question_payload(
        question, state, include_correct=False
    )
    if index is not None:
        payload["index"] = index
    return payload


def question_event_payload(question, state, include_correct):
    return {
        "state": state.snapshot(),
        "question": _state_question_payload(question, state, include_correct),
    }


def _current_question(state):
    if state.current_question_id is None:
        return None
    return (
        Question.objects.filter(pk=state.current_question_id)
        .prefetch_related("options")
        .first()
    )


def host_game_state(game):
    state = game_state_store.ensure(game)
    payload = state.snapshot()
    payload.update(
        {
            "code": game.code,
            "status": game.status,
            "question_set_title": game.question_set.title,
            "participant_count": game.participants.filter(
                abandoned_at__isnull=True
            ).count(),
            "answered_count": 0,
            "option_counts": [],
            "leaderboard": live_leaderboard(game),
        }
    )
    question = _current_question(state)
    if question is not None:
        stats = question_stats(game, question)
        payload["current_question"] = question_payload(
            question, include_correct=True
        )
        payload["answered_count"] = stats["answered_count"]
        payload["option_counts"] = stats["option_counts"]
    return payload


def guest_snapshot(game, participant):
    state = game_state_store.ensure(game)
    payload = state.snapshot()
    payload.update(
        {
            "game_title": game.question_set.title,
            "participant": participant_stats(participant),
        }
    )
    question = _current_question(state)
    if question is not None:
        payload["question"] = guest_question_payload(question, state)
    return payload


def correct_option_ids(question):
    return list(
        question.options.filter(is_correct=True).values_list("id", flat=True)
    )


def live_leaderboard(game):
    """Active participants with the rank they had before the current question."""
    state = game_state_store.ensure(game)
    return build_leaderboard(
        game,
        previous_ranks=state.previous_ranks,
        active_only=True,
    )


def leaderboard_payload(game):
    return {"leaderboard": live_leaderboard(game)}


def broadcast_question_end(game, state, question):
    """Events for a question closed and revealed by the server (time up or
    everyone answered)."""
    rows = live_leaderboard(game)
    broadcast_game(game.code, "question_closed", {"state": state.snapshot()})
    if question is not None:
        broadcast_host(game.code, "question_stats", question_stats(game, question))
        broadcast_game(
            game.code,
            "question_revealed",
            {
                "state": state.snapshot(),
                "question_id": question.id,
                "correct_option_ids": correct_option_ids(question),
                "leaderboard": rows,
            },
        )
    broadcast_game(game.code, "leaderboard_updated", {"leaderboard": rows})


def reveal_if_everyone_answered(game, question):
    """Close the open question early once every active participant answered."""
    from .services import everyone_answered

    if not everyone_answered(game, question):
        return None
    state = game_state_store.reveal_early(game.code, question.id)
    if state is not None:
        broadcast_question_end(game, state, question)
    return state
