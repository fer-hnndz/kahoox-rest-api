from django.db import models


class QuestionType(models.IntegerChoices):
    SINGLE_CHOICE = 1, "Single choice"
    MULTIPLE_CHOICE = 2, "Multiple choice"
    TRUE_OR_FALSE = 3, "True or false"


class QuestionSetVisibility(models.IntegerChoices):
    DRAFT = 0, "Draft"
    PUBLIC = 1, "Public"
    PRIVATE = 2, "Private"


class GameStatus(models.IntegerChoices):
    LOBBY = 0, "Lobby"
    RUNNING = 1, "Running"
    FINISHED = 2, "Finished"
