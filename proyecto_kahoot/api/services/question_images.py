from django.conf import settings
from django.db import transaction
from ninja.errors import HttpError

from restapi.models import StoredImage

# Magic bytes -> MIME type. We sniff the content instead of trusting the
# filename or the client-provided content type.
_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)

IMAGE_URL_PREFIX = "/api/public/images/"


def detect_content_type(head):
    for signature, content_type in _SIGNATURES:
        if head.startswith(signature):
            return content_type
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def image_url(question):
    # image_id is the StoredImage key: no extra query and no bytes loaded.
    return f"{IMAGE_URL_PREFIX}{question.image_id}" if question.image_id else None


def _replace(question, image):
    previous = question.image_id
    question.image = image
    question.save(update_fields=["image", "updated_at"])
    if previous:
        StoredImage.objects.filter(pk=previous).delete()


def set_question_image(question, uploaded):
    if uploaded.size > settings.QUESTION_IMAGE_MAX_BYTES:
        raise HttpError(413, "Image is larger than 5 MB")

    content = uploaded.read()
    content_type = detect_content_type(content[:12])
    if content_type is None:
        raise HttpError(415, "Image must be PNG, JPG, GIF or WEBP")

    with transaction.atomic():
        image = StoredImage.objects.create(content_type=content_type, data=content)
        _replace(question, image)
    return question


def remove_question_image(question):
    if not question.image_id:
        return question
    with transaction.atomic():
        _replace(question, None)
    return question


def copy_question_image(source, target):
    """Give `target` its own copy so deleting one never breaks the other."""
    if not source.image_id:
        return
    original = StoredImage.objects.get(pk=source.image_id)
    target.image = StoredImage.objects.create(
        content_type=original.content_type, data=original.data
    )
    target.save(update_fields=["image"])


def delete_images(keys):
    keys = [key for key in keys if key]
    if keys:
        StoredImage.objects.filter(pk__in=keys).delete()
