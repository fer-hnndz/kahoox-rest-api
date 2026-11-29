from django.db import models
from django.core.validators import MinLengthValidator

from restapi.custom_types import QuestionType, QuestionSetVisibility

# Create your models here.


class User(models.Model):
    username = models.CharField(
        max_length=80,
        unique=True,
        null=False,
        validators=[
            MinLengthValidator(limit_value=10, message="MIN_USERNAME_LENGTH_10")
        ],
    )
    password_hash = models.TextField()
    display_name = models.CharField(
        max_length=200,
        null=False,
        validators=[
            MinLengthValidator(limit_value=10, message="MIN_USERNAME_LENGTH_10")
        ],
    )
    created_at = models.DateTimeField("Created At")
    updated_at = models.DateTimeField("Updated At")


class QuestionSet(models.Model):
    author = models.ForeignKey(User, on_delete=models.CASCADE, null=False)
    created_at = models.DateTimeField("Created At")
    updated_at = models.DateTimeField("Updated At")
    title = models.CharField(
        max_length=150, validators=[MinLengthValidator(limit_value=10)]
    )
    visibility = models.IntegerField(default=QuestionSetVisibility.DRAFT, null=False)
    shuffle_questions = models.BooleanField(null=False, default=False)


class Question(models.Model):
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE, null=False)
    created_at = models.DateTimeField("Created At")
    updated_at = models.DateTimeField("Updated At")
    idx = models.IntegerField(null=False)
    question_type = models.IntegerField(null=False, default=QuestionType.SINGLE_CHOICE)


class QuestionOption(models.Model):
    question_id = models.ForeignKey(Question, on_delete=models.CASCADE, null=False)
    created_at = models.DateTimeField("Created At")
    updated_at = models.DateTimeField("Updated At")
    idx = models.IntegerField(null=False)
    is_correct = models.BooleanField(default=False, null=False)
    label = models.TextField(max_length=350)
