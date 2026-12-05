import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from ninja.errors import HttpError

from restapi.models import Question

# Magic bytes → extension. We sniff the content instead of trusting the
# filename or the client-provided content type.
_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
)


def _detect_extension(head):
    for signature, extension in _SIGNATURES:
        if head.startswith(signature):
            return extension
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def image_url(question):
    return question.image.url if question.image else None


def _delete_file_on_commit(name):
    if not name:
        return
    storage = Question._meta.get_field("image").storage
    transaction.on_commit(lambda: storage.delete(name))


def set_question_image(question, uploaded):
    if uploaded.size > settings.QUESTION_IMAGE_MAX_BYTES:
        raise HttpError(413, "Image is larger than 5 MB")

    content = uploaded.read()
    extension = _detect_extension(content[:12])
    if extension is None:
        raise HttpError(415, "Image must be PNG, JPG, GIF or WEBP")

    previous = question.image.name
    question.image.save(
        f"{uuid.uuid4().hex}.{extension}", ContentFile(content), save=True
    )
    _delete_file_on_commit(previous)
    return question


def remove_question_image(question):
    previous = question.image.name
    if not previous:
        return question
    question.image = ""
    question.save(update_fields=["image", "updated_at"])
    _delete_file_on_commit(previous)
    return question


def copy_question_image(source, target):
    """Give `target` its own copy so deleting one never breaks the other."""
    if not source.image:
        return
    with source.image.open("rb") as handle:
        content = handle.read()
    extension = source.image.name.rsplit(".", 1)[-1]
    target.image.save(
        f"{uuid.uuid4().hex}.{extension}", ContentFile(content), save=True
    )


def delete_image_files(names):
    for name in names:
        _delete_file_on_commit(name)
