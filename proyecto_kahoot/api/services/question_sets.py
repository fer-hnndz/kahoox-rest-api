from django.shortcuts import get_object_or_404

from restapi.models import QuestionSet

from ..schemas import OptionOut


def owned_question_set(request, set_id):
    return get_object_or_404(QuestionSet, pk=set_id, author=request.user)


def serialize_question(question):
    return {
        "id": question.id,
        "idx": question.idx,
        "text": question.text,
        "question_type": question.question_type,
        "time_limit_seconds": question.time_limit_seconds,
        "options": [OptionOut.from_orm(option) for option in question.options.all()],
    }
