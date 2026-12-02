from django.shortcuts import get_object_or_404
from ninja import Router

from restapi.custom_types import QuestionSetVisibility
from restapi.models import QuestionSet

from ..schemas import PublicQuestionSetOut
from ..services import serialize_public_question_set


public_router = Router(tags=["public"])


@public_router.get(
    "/question-sets/{set_id}", response=PublicQuestionSetOut
)
def public_question_set(request, set_id: int):
    question_set = get_object_or_404(
        QuestionSet,
        pk=set_id,
        visibility=QuestionSetVisibility.PUBLIC,
    )
    return serialize_public_question_set(question_set)
