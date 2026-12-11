import uuid

import django.db.models.deletion
from django.core.files.storage import default_storage
from django.db import migrations, models

import restapi.models


def _new_key():
    return uuid.uuid4().hex


def _content_type(head):
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def files_to_database(apps, schema_editor):
    """Copy every uploaded question image file into StoredImage."""
    Question = apps.get_model("restapi", "Question")
    StoredImage = apps.get_model("restapi", "StoredImage")
    for question in Question.objects.exclude(image="").iterator():
        name = question.image.name
        if not name or not default_storage.exists(name):
            continue
        with default_storage.open(name, "rb") as handle:
            data = handle.read()
        content_type = _content_type(data[:12])
        if content_type is None:
            continue
        question.image_ref = StoredImage.objects.create(
            key=_new_key(), content_type=content_type, data=data
        )
        question.save(update_fields=["image_ref"])


class Migration(migrations.Migration):

    dependencies = [
        ("restapi", "0006_base_points_1000"),
    ]

    operations = [
        migrations.CreateModel(
            name="StoredImage",
            fields=[
                (
                    "key",
                    models.CharField(
                        default=restapi.models.new_image_key,
                        editable=False,
                        max_length=32,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("content_type", models.CharField(max_length=32)),
                ("data", models.BinaryField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.AddField(
            model_name="question",
            name="image_ref",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="restapi.storedimage",
            ),
        ),
        migrations.RunPython(files_to_database, migrations.RunPython.noop),
        migrations.RemoveField(model_name="question", name="image"),
        migrations.RenameField(
            model_name="question", old_name="image_ref", new_name="image"
        ),
    ]
