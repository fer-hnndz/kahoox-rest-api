from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from ninja import Router

from restapi.custom_types import QuestionSetVisibility
from restapi.models import QuestionSet, StoredImage

from ..schemas import PublicQuestionSetOut
from ..services import serialize_public_question_set


public_router = Router(tags=["public"])


@public_router.get("/images/{key}", auth=None, include_in_schema=True)
def stored_image(request, key: str):
    """Question images, served from the database. The key changes with every
    upload, so the response can be cached forever."""
    image = get_object_or_404(StoredImage, pk=key)
    response = HttpResponse(bytes(image.data), content_type=image.content_type)
    response["Cache-Control"] = "public, max-age=31536000, immutable"
    response["X-Content-Type-Options"] = "nosniff"
    return response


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
