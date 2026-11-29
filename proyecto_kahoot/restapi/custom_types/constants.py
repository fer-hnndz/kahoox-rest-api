from enum import Enum


class QuestionType(Enum):
    SINGLE_CHOICE = 1
    MULTIPLE_CHOICE = 2
    TRUE_OR_FALSE = 3


class QuestionSetVisibility(Enum):
    DRAFT = 0
    PUBLIC = 1
    PRIVATE = 2
