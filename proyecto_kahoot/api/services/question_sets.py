from types import SimpleNamespace

from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from restapi.custom_types import QuestionType
from restapi.models import Question, QuestionOption, QuestionSet

from ..schemas import OptionOut
from .question_images import copy_question_image, delete_image_files, image_url


def owned_question_set(request, set_id):
    return get_object_or_404(QuestionSet, pk=set_id, author=request.user)


def owned_question(request, set_id, question_id):
    question_set = owned_question_set(request, set_id)
    return get_object_or_404(
        Question, pk=question_id, question_set=question_set
    )


def serialize_question(question):
    return {
        "id": question.id,
        "idx": question.idx,
        "text": question.text,
        "question_type": question.question_type,
        "time_limit_seconds": question.time_limit_seconds,
        "image_url": image_url(question),
        "options": [OptionOut.from_orm(option) for option in question.options.all()],
    }


def serialize_question_set_detail(question_set):
    return {
        "id": question_set.id,
        "title": question_set.title,
        "subject": question_set.subject,
        "description": question_set.description,
        "visibility": question_set.visibility,
        "shuffle_questions": question_set.shuffle_questions,
        "shuffle_options": question_set.shuffle_options,
        "base_points": question_set.base_points,
        "questions": [
            serialize_question(question)
            for question in question_set.questions.prefetch_related("options")
        ],
    }


def serialize_public_question_set(question_set):
    return {
        "id": question_set.id,
        "title": question_set.title,
        "subject": question_set.subject,
        "description": question_set.description,
        "base_points": question_set.base_points,
        "questions": [
            {
                "id": question.id,
                "idx": question.idx,
                "text": question.text,
                "question_type": question.question_type,
                "time_limit_seconds": question.time_limit_seconds,
                "image_url": image_url(question),
                "options": [
                    {"id": option.id, "idx": option.idx, "label": option.label}
                    for option in question.options.all()
                ],
            }
            for question in question_set.questions.prefetch_related("options")
        ],
    }


def validate_question_payload(payload):
    if not 2 <= len(payload.options) <= 6:
        raise HttpError(422, "A question needs between 2 and 6 options")

    correct_count = sum(option.is_correct for option in payload.options)
    if correct_count == 0:
        raise HttpError(422, "At least one option must be correct")
    if (
        payload.question_type
        in (QuestionType.SINGLE_CHOICE, QuestionType.TRUE_OR_FALSE)
        and correct_count != 1
    ):
        raise HttpError(422, "This question type requires exactly one correct option")


def _create_options(question, options):
    QuestionOption.objects.bulk_create(
        [
            QuestionOption(
                question=question,
                idx=option_index,
                label=option.label,
                is_correct=option.is_correct,
            )
            for option_index, option in enumerate(options)
        ]
    )


def _copy_options(source_question, target_question):
    QuestionOption.objects.bulk_create(
        [
            QuestionOption(
                question=target_question,
                idx=option.idx,
                label=option.label,
                is_correct=option.is_correct,
            )
            for option in source_question.options.all()
        ]
    )


def create_question(question_set, payload, idx):
    validate_question_payload(payload)
    with transaction.atomic():
        question = Question.objects.create(
            question_set=question_set,
            idx=idx,
            text=payload.text,
            question_type=payload.question_type,
            time_limit_seconds=payload.time_limit_seconds,
        )
        _create_options(question, payload.options)
    return question


def replace_question_options(question, options):
    """Update options in place (by position) so past answers keep their links."""
    existing = list(question.options.order_by("idx"))
    for option_index, option in enumerate(options):
        if option_index < len(existing):
            current = existing[option_index]
            current.label = option.label
            current.is_correct = option.is_correct
            current.save(update_fields=["label", "is_correct", "updated_at"])
        else:
            QuestionOption.objects.create(
                question=question,
                idx=option_index,
                label=option.label,
                is_correct=option.is_correct,
            )
    for extra in existing[len(options):]:
        extra.delete()


def update_question(question, payload):
    data = payload.model_dump(exclude_unset=True)
    question_type = data.get("question_type", question.question_type)
    options = payload.options

    if options is not None:
        validate_question_payload(
            SimpleNamespace(question_type=question_type, options=options)
        )
    else:
        correct_count = question.options.filter(is_correct=True).count()
        if (
            question_type
            in (QuestionType.SINGLE_CHOICE, QuestionType.TRUE_OR_FALSE)
            and correct_count != 1
        ):
            raise HttpError(
                422, "This question type requires exactly one correct option"
            )

    with transaction.atomic():
        question.text = data.get("text", question.text)
        question.question_type = question_type
        question.time_limit_seconds = data.get(
            "time_limit_seconds", question.time_limit_seconds
        )
        question.save()
        if options is not None:
            replace_question_options(question, options)
    return question


def reindex_questions(question_set, ordered_ids):
    current_ids = set(question_set.questions.values_list("id", flat=True))
    if len(ordered_ids) != len(current_ids) or set(ordered_ids) != current_ids:
        raise HttpError(422, "question_ids must contain every question exactly once")

    with transaction.atomic():
        Question.objects.filter(question_set=question_set).update(
            idx=F("idx") + 1000
        )
        questions = {
            question.id: question
            for question in question_set.questions.all()
        }
        for index, question_id in enumerate(ordered_ids):
            questions[question_id].idx = index
        Question.objects.bulk_update(questions.values(), ["idx"])


def delete_question(question):
    # Past answers stay (with question = NULL) so game scores remain intact.
    question_set = question.question_set
    with transaction.atomic():
        delete_image_files([question.image.name])
        question.delete()
        remaining_ids = list(
            question_set.questions.values_list("id", flat=True)
        )
        if remaining_ids:
            reindex_questions(question_set, remaining_ids)


def duplicate_question(question):
    with transaction.atomic():
        duplicate = Question.objects.create(
            question_set=question.question_set,
            idx=question.question_set.questions.count(),
            text=question.text,
            question_type=question.question_type,
            time_limit_seconds=question.time_limit_seconds,
        )
        _copy_options(question, duplicate)
        copy_question_image(question, duplicate)
    return duplicate


def duplicate_question_set(question_set):
    with transaction.atomic():
        duplicate = QuestionSet.objects.create(
            author=question_set.author,
            title=f"{question_set.title} (copy)"[:150],
            subject=question_set.subject,
            description=question_set.description,
            visibility=question_set.visibility,
            shuffle_questions=question_set.shuffle_questions,
            shuffle_options=question_set.shuffle_options,
            base_points=question_set.base_points,
        )
        for question in question_set.questions.prefetch_related("options"):
            copied = Question.objects.create(
                question_set=duplicate,
                idx=question.idx,
                text=question.text,
                question_type=question.question_type,
                time_limit_seconds=question.time_limit_seconds,
            )
            _copy_options(question, copied)
            copy_question_image(question, copied)
    return duplicate


def bulk_replace_questions(question_set, payloads):
    with transaction.atomic():
        delete_image_files(
            question_set.questions.exclude(image="").values_list("image", flat=True)
        )
        question_set.questions.all().delete()
        return [
            create_question(question_set, payload, index)
            for index, payload in enumerate(payloads)
        ]
