from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from restapi.models import (
    Game,
    GameAnswer,
    GameParticipant,
    Question,
    QuestionOption,
    QuestionSet,
    User,
)


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + ((None, {"fields": ["display_name"]}),)
    add_fieldsets = UserAdmin.add_fieldsets + ((None, {"fields": ["display_name"]}),)


admin.site.register(
    [QuestionSet, Question, QuestionOption, Game, GameParticipant, GameAnswer]
)
