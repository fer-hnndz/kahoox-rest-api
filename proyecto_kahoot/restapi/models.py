import uuid
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.validators import MinLengthValidator
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from restapi.custom_types import GameStatus, QuestionSetVisibility, QuestionType


DEFAULT_AVATAR_COLOR = "#46178f"


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField("Created At", auto_now_add=True)
    updated_at = models.DateTimeField("Updated At", auto_now=True)

    class Meta:
        abstract = True


class User(AbstractUser):
    username = models.CharField(max_length=80, unique=True)
    display_name = models.CharField(
        max_length=200,
        validators=[MinLengthValidator(10, "MIN_DISPLAY_NAME_LENGTH_10")],
    )
    updated_at = models.DateTimeField("Updated At", auto_now=True)

    USERNAME_FIELD = "username"


class HostToken(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="api_tokens"
    )
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField("Created At", auto_now_add=True)
    expires_at = models.DateTimeField("Expires At")

    def __str__(self):
        return f"{self.user.username} token"


class QuestionSet(TimeStampedModel):
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="question_sets"
    )
    title = models.CharField(max_length=150, validators=[MinLengthValidator(10)])
    subject = models.CharField(max_length=80, blank=True, default="")
    description = models.CharField(max_length=500, blank=True, default="")
    visibility = models.IntegerField(
        choices=QuestionSetVisibility.choices, default=QuestionSetVisibility.DRAFT
    )
    shuffle_questions = models.BooleanField(default=False)
    shuffle_options = models.BooleanField(default=False)
    base_points = models.PositiveIntegerField(default=1000)

    class Meta:
        ordering = ["-created_at"]


def new_image_key():
    return uuid.uuid4().hex


class StoredImage(models.Model):
    """Raw image bytes kept in the database (no file storage or buckets).

    The key is random so the public URL cannot be guessed from an id.
    """

    key = models.CharField(
        primary_key=True, max_length=32, default=new_image_key, editable=False
    )
    content_type = models.CharField(max_length=32)
    data = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)


class Question(TimeStampedModel):
    question_set = models.ForeignKey(
        QuestionSet, on_delete=models.CASCADE, related_name="questions"
    )
    idx = models.PositiveIntegerField()
    text = models.CharField(max_length=500, validators=[MinLengthValidator(3)])
    question_type = models.IntegerField(
        choices=QuestionType.choices, default=QuestionType.SINGLE_CHOICE
    )
    time_limit_seconds = models.PositiveIntegerField(default=20)
    image = models.ForeignKey(
        StoredImage,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        ordering = ["idx"]
        constraints = [
            models.UniqueConstraint(
                fields=["question_set", "idx"], name="uniq_question_idx_per_set"
            ),
        ]


class QuestionOption(TimeStampedModel):
    question = models.ForeignKey(
        Question, on_delete=models.CASCADE, related_name="options"
    )
    idx = models.PositiveIntegerField()
    label = models.CharField(max_length=350)
    is_correct = models.BooleanField(default=False)

    class Meta:
        ordering = ["idx"]
        constraints = [
            models.UniqueConstraint(
                fields=["question", "idx"], name="uniq_option_idx_per_question"
            ),
        ]


class Game(TimeStampedModel):
    code = models.CharField(max_length=8, unique=True)
    host = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="games"
    )
    question_set = models.ForeignKey(
        QuestionSet, on_delete=models.PROTECT, related_name="games"
    )
    status = models.IntegerField(choices=GameStatus.choices, default=GameStatus.LOBBY)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    # Frozen when the game starts so later edits to the set don't change it.
    shuffle_questions = models.BooleanField(default=False)
    shuffle_options = models.BooleanField(default=False)
    base_points = models.PositiveIntegerField(default=1000)
    question_order = models.JSONField(default=list)

    class Meta:
        ordering = ["-created_at"]


class GameParticipant(TimeStampedModel):
    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="participants")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="game_participations",
    )
    token_hash = models.CharField(max_length=64)
    nickname = models.CharField(max_length=80)
    avatar_color = models.CharField(max_length=7, default=DEFAULT_AVATAR_COLOR)
    score = models.IntegerField(default=0)
    streak = models.PositiveIntegerField(default=0)
    last_seen_at = models.DateTimeField(default=timezone.now)
    abandoned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["game", "token_hash"], name="uniq_guest_token_per_game"
            ),
            models.UniqueConstraint(
                Lower("nickname"),
                "game",
                name="uniq_nickname_per_game",
            ),
        ]


class GameAnswer(TimeStampedModel):
    participant = models.ForeignKey(
        GameParticipant, on_delete=models.CASCADE, related_name="answers"
    )
    # Questions can be edited or removed after a game; answers survive.
    question = models.ForeignKey(
        Question,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="answers",
    )
    selected_options = models.ManyToManyField(
        QuestionOption, related_name="answers", blank=True
    )
    elapsed_ms = models.PositiveIntegerField()
    is_correct = models.BooleanField(default=False)
    points_awarded = models.IntegerField(default=0)
    streak_after = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["participant", "question"], name="uniq_answer_per_question"
            ),
        ]
