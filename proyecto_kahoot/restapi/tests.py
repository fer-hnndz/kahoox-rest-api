import json

from django.test import RequestFactory, TestCase
from django.utils import timezone

from restapi.custom_types import GameStatus, QuestionSetVisibility, QuestionType
from restapi.guest_auth import (
    create_guest,
    participant_for_token,
    participant_from_request,
)
from restapi.models import (
    Game,
    GameParticipant,
    Question,
    QuestionOption,
    QuestionSet,
    User,
)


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

    def test_identity_comes_from_bearer_header_not_body(self):
        guest, token = create_guest(self.game, "guest one")
        request = RequestFactory().get(
            "/", HTTP_AUTHORIZATION=f"Bearer {token}"
        )

        self.assertEqual(participant_from_request(self.game, request).pk, guest.pk)

        wrong_scheme = RequestFactory().get(
            "/", HTTP_AUTHORIZATION=f"Guest {token}"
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


class ApiTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            username="host_user_123",
            password="password123",
            display_name="Host User 123",
        )
        self.client.force_login(self.host)

    def post_json(self, path, payload=None, **extra):
        return self.client.post(
            path,
            data=json.dumps(payload or {}),
            content_type="application/json",
            **extra,
        )

    def test_openapi_schema_and_scalar_docs_are_served(self):
        schema_response = self.client.get("/api/openapi.json")

        self.assertEqual(schema_response.status_code, 200)
        schema = schema_response.json()
        self.assertTrue(
            any("question-sets" in path for path in schema["paths"])
        )
        self.assertEqual(self.client.get("/api/docs").status_code, 200)

    def test_host_can_build_quiz_and_start_game(self):
        created = self.post_json(
            "/api/host/question-sets",
            {"title": "General knowledge quiz"},
        )
        self.assertEqual(created.status_code, 200)
        set_id = created.json()["id"]

        added = self.post_json(
            f"/api/host/question-sets/{set_id}/questions",
            {
                "text": "What is 2 + 2?",
                "options": [
                    {"label": "4", "is_correct": True},
                    {"label": "5", "is_correct": False},
                ],
            },
        )
        self.assertEqual(added.status_code, 200)
        self.assertEqual(len(added.json()["options"]), 2)

        game_response = self.client.post(f"/api/host/games?set_id={set_id}")
        self.assertEqual(game_response.status_code, 200)
        code = game_response.json()["code"]

        started = self.client.post(f"/api/host/games/{code}/start")
        self.assertEqual(started.status_code, 200)
        self.assertEqual(started.json()["status"], GameStatus.RUNNING)
        self.assertEqual(len(started.json()["question_order"]), 1)

    def test_guest_can_join_answer_and_read_leaderboard(self):
        question_set = QuestionSet.objects.create(
            author=self.host, title="A long enough title"
        )
        question = Question.objects.create(
            question_set=question_set, idx=0, text="What is 2 + 2?"
        )
        correct = QuestionOption.objects.create(
            question=question, idx=0, label="4", is_correct=True
        )
        wrong = QuestionOption.objects.create(
            question=question, idx=1, label="5", is_correct=False
        )
        game = Game.objects.create(
            code="ABC123",
            host=self.host,
            question_set=question_set,
        )

        joined = self.post_json(
            "/api/guest/games/ABC123/join", {"nickname": "guest one"}
        )
        self.assertEqual(joined.status_code, 200)
        token = joined.json()["token"]
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"}

        game.status = GameStatus.RUNNING
        game.started_at = timezone.now()
        game.question_order = [question.id]
        game.save(update_fields=["status", "started_at", "question_order"])

        answered = self.post_json(
            "/api/guest/games/ABC123/answers",
            {
                "question_id": question.id,
                "option_ids": [correct.id],
                "elapsed_ms": 1000,
            },
            **headers,
        )
        self.assertEqual(answered.status_code, 200)
        self.assertTrue(answered.json()["is_correct"])
        self.assertGreater(answered.json()["points_awarded"], 0)

        state = self.client.get("/api/guest/games/ABC123/state", **headers)
        self.assertEqual(state.status_code, 200)
        self.assertEqual(state.json()["answered_count"], 1)

        leaderboard = self.client.get(
            "/api/guest/games/ABC123/leaderboard", **headers
        )
        self.assertEqual(leaderboard.status_code, 200)
        self.assertEqual(leaderboard.json()[0]["nickname"], "guest one")

        repeated = self.post_json(
            "/api/guest/games/ABC123/answers",
            {
                "question_id": question.id,
                "option_ids": [wrong.id],
                "elapsed_ms": 1000,
            },
            **headers,
        )
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(
            repeated.json()["points_awarded"],
            answered.json()["points_awarded"],
        )
        self.assertEqual(game.participants.get().answers.count(), 1)

    def test_guest_token_cannot_be_used_in_another_game(self):
        question_set = QuestionSet.objects.create(
            author=self.host, title="A long enough title"
        )
        game = Game.objects.create(
            code="ABC123",
            host=self.host,
            question_set=question_set,
            status=GameStatus.RUNNING,
            started_at=timezone.now(),
        )
        other_game = Game.objects.create(
            code="XYZ789",
            host=self.host,
            question_set=question_set,
            status=GameStatus.RUNNING,
            started_at=timezone.now(),
        )
        _, token = create_guest(game, "guest one")

        response = self.client.post(
            "/api/guest/games/XYZ789/answers",
            data=json.dumps(
                {"question_id": 1, "option_ids": [1], "elapsed_ms": 0}
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(other_game.participants.count(), 0)

    def test_guest_answer_requires_token(self):
        response = self.client.post(
            "/api/guest/games/ABC123/answers",
            data=json.dumps(
                {"question_id": 1, "option_ids": [1], "elapsed_ms": 0}
            ),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 401)


    def test_discover_returns_only_public_question_sets(self):
        public = QuestionSet.objects.create(
            author=self.host,
            title="Public quiz title",
            visibility=QuestionSetVisibility.PUBLIC,
        )
        QuestionSet.objects.create(
            author=self.host, title="Private quiz title"
        )

        response = self.client.get("/api/host/question-sets/discover")

        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.json()], [public.id])


class AuthEndpointTests(TestCase):
    def post_json(self, path, payload):
        return self.client.post(
            path, data=json.dumps(payload), content_type="application/json"
        )

    def test_csrf_endpoint_returns_token_and_sets_cookie(self):
        response = self.client.get("/api/auth/csrf")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["csrfToken"])
        self.assertIn("csrftoken", response.cookies)

    def test_register_login_me_and_logout(self):
        registered = self.post_json(
            "/api/auth/register",
            {
                "username": "teacher_user_123",
                "display_name": "Teacher User 123",
                "password": "Sup3rSecret!2026",
            },
        )
        self.assertEqual(registered.status_code, 200)
        self.assertEqual(registered.json()["username"], "teacher_user_123")

        me = self.client.get("/api/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["display_name"], "Teacher User 123")

        logged_out = self.client.post("/api/auth/logout")
        self.assertEqual(logged_out.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

        logged_in = self.post_json(
            "/api/auth/login",
            {"username": "teacher_user_123", "password": "Sup3rSecret!2026"},
        )
        self.assertEqual(logged_in.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)

    def test_login_with_wrong_password_is_rejected(self):
        User.objects.create_user(
            username="teacher_user_123",
            display_name="Teacher User 123",
            password="Sup3rSecret!2026",
        )

        response = self.post_json(
            "/api/auth/login",
            {"username": "teacher_user_123", "password": "wrong-password"},
        )

        self.assertEqual(response.status_code, 401)

    def test_me_requires_authentication(self):
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_duplicate_register_is_rejected(self):
        payload = {
            "username": "teacher_user_123",
            "display_name": "Teacher User 123",
            "password": "Sup3rSecret!2026",
        }
        self.assertEqual(self.post_json("/api/auth/register", payload).status_code, 200)
        self.assertEqual(self.post_json("/api/auth/register", payload).status_code, 409)

    def test_weak_password_is_rejected(self):
        response = self.post_json(
            "/api/auth/register",
            {
                "username": "teacher_user_123",
                "display_name": "Teacher User 123",
                "password": "123456789",
            },
        )

        self.assertEqual(response.status_code, 422)
