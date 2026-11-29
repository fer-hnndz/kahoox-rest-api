from django.test import RequestFactory, TestCase

from restapi.custom_types import QuestionType
from restapi.guest_auth import (
    create_guest,
    participant_for_token,
    participant_from_request,
)
from restapi.models import Game, GameParticipant, Question, QuestionSet, User


class GuestAuthTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            username="host_user_123",
            password="password123",
            display_name="Host User 123",
        )
        question_set = QuestionSet.objects.create(
            author=self.host, title="A long enough title"
        )
        self.game = Game.objects.create(
            code="ABC123", host=self.host, question_set=question_set
        )
        self.other_game = Game.objects.create(
            code="XYZ789", host=self.host, question_set=question_set
        )

    def test_token_resolves_only_its_own_participant(self):
        guest, token = create_guest(self.game, "guest one")
        other, other_token = create_guest(self.game, "guest two")

        self.assertEqual(participant_for_token(self.game, token).pk, guest.pk)
        self.assertEqual(participant_for_token(self.game, other_token).pk, other.pk)
        self.assertNotEqual(guest.token_hash, token)

    def test_token_is_scoped_to_one_game(self):
        _, token = create_guest(self.game, "guest one")

        with self.assertRaises(GameParticipant.DoesNotExist):
            participant_for_token(self.other_game, token)

    def test_unknown_token_is_rejected(self):
        create_guest(self.game, "guest one")

        with self.assertRaises(GameParticipant.DoesNotExist):
            participant_for_token(self.game, "not-a-real-token")

    def test_identity_comes_from_header_not_body(self):
        guest, token = create_guest(self.game, "guest one")
        request = RequestFactory().get(
            "/", HTTP_AUTHORIZATION=f"Guest {token}"
        )

        self.assertEqual(participant_from_request(self.game, request).pk, guest.pk)

        wrong_scheme = RequestFactory().get(
            "/", HTTP_AUTHORIZATION=f"Bearer {token}"
        )
        with self.assertRaises(GameParticipant.DoesNotExist):
            participant_from_request(self.game, wrong_scheme)


class ModelDefaultsTests(TestCase):
    def test_timestamps_and_choice_defaults(self):
        host = User.objects.create_user(
            username="host_user_123",
            password="password123",
            display_name="Host User 123",
        )
        question_set = QuestionSet.objects.create(
            author=host, title="A long enough title"
        )
        question = Question.objects.create(
            question_set=question_set, idx=0, text="What is 2 + 2?"
        )

        self.assertIsNotNone(question.created_at)
        self.assertIsNotNone(question.updated_at)
        self.assertEqual(question.question_type, QuestionType.SINGLE_CHOICE)
        self.assertEqual(question.question_type, 1)
