import json
import shutil
import tempfile
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from api.game_clock import process_expired_questions, process_inactive_players
from api.state import game_state_store
from restapi.custom_types import GameStatus, QuestionSetVisibility, QuestionType
from restapi.guest_auth import (
    create_guest,
    participant_for_token,
    participant_from_request,
)
from restapi.host_auth import create_host_token
from restapi.models import (
    StoredImage,
    Game,
    GameAnswer,
    GameParticipant,
    HostToken,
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
        request = RequestFactory().get("/", HTTP_AUTHORIZATION=f"Bearer {token}")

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
        self.host_token = create_host_token(self.host)

    def host_headers(self):
        return {"HTTP_AUTHORIZATION": f"Bearer {self.host_token}"}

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
        self.assertTrue(any("question-sets" in path for path in schema["paths"]))
        self.assertEqual(self.client.get("/api/docs").status_code, 200)

    def test_host_can_build_quiz_and_start_game(self):
        created = self.post_json(
            "/api/host/question-sets",
            {"title": "General knowledge quiz"},
            **self.host_headers(),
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
            **self.host_headers(),
        )
        self.assertEqual(added.status_code, 200)
        self.assertEqual(len(added.json()["options"]), 2)

        game_response = self.client.post(
            f"/api/host/games?set_id={set_id}", **self.host_headers()
        )
        self.assertEqual(game_response.status_code, 200)
        code = game_response.json()["code"]
        self.assertRegex(code, r"^\d{6}$")

        started = self.client.post(
            f"/api/host/games/{code}/start", **self.host_headers()
        )
        self.assertEqual(started.status_code, 200)
        self.assertEqual(started.json()["status"], GameStatus.RUNNING)
        self.assertEqual(len(started.json()["question_order"]), 1)

    def test_host_routes_reject_session_without_token(self):
        self.client.force_login(self.host)

        response = self.client.get("/api/host/question-sets")

        self.assertEqual(response.status_code, 401)

    def test_host_routes_reject_guest_token(self):
        question_set = QuestionSet.objects.create(
            author=self.host, title="A long enough title"
        )
        game = Game.objects.create(
            code="ABC123", host=self.host, question_set=question_set
        )
        _, guest_token = create_guest(game, "guest one")

        response = self.client.get(
            "/api/host/question-sets",
            HTTP_AUTHORIZATION=f"Bearer {guest_token}",
        )

        self.assertEqual(response.status_code, 401)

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
        # A second player keeps the question open after the first answer.
        self.post_json(
            "/api/guest/games/ABC123/join", {"nickname": "guest two"}
        )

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
        self.assertEqual(
            leaderboard.json()["items"][0]["nickname"], "guest one"
        )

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
        self.assertEqual(
            game.participants.get(nickname="guest one").answers.count(), 1
        )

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
        QuestionSet.objects.create(author=self.host, title="Private quiz title")

        response = self.client.get(
            "/api/host/question-sets/discover", **self.host_headers()
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row["id"] for row in response.json()["items"]], [public.id]
        )


class QuizEditorTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            username="host_user_123",
            password="password123",
            display_name="Host User 123",
        )
        self.host_token = create_host_token(self.host)
        self.question_set = QuestionSet.objects.create(
            author=self.host, title="Editor quiz title"
        )
        self.q1 = self.make_question(0, "First question?")
        self.q2 = self.make_question(1, "Second question?")

    def make_question(self, idx, text):
        question = Question.objects.create(
            question_set=self.question_set, idx=idx, text=text
        )
        QuestionOption.objects.create(
            question=question, idx=0, label="Correct", is_correct=True
        )
        QuestionOption.objects.create(
            question=question, idx=1, label="Wrong", is_correct=False
        )
        return question

    def headers(self):
        return {"HTTP_AUTHORIZATION": f"Bearer {self.host_token}"}

    def send_json(self, method, path, payload):
        return getattr(self.client, method)(
            path,
            data=json.dumps(payload),
            content_type="application/json",
            **self.headers(),
        )

    def question_payload(self, text="Updated question?", correct_count=1):
        return {
            "text": text,
            "question_type": QuestionType.SINGLE_CHOICE,
            "time_limit_seconds": 30,
            "options": [
                {"label": f"Option {index}", "is_correct": index < correct_count}
                for index in range(3)
            ],
        }

    def test_update_question_replaces_options(self):
        response = self.send_json(
            "patch",
            f"/api/host/question-sets/{self.question_set.id}/questions/{self.q1.id}",
            self.question_payload(),
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["text"], "Updated question?")
        self.assertEqual(body["time_limit_seconds"], 30)
        self.assertEqual(len(body["options"]), 3)
        self.q1.refresh_from_db()
        self.assertEqual(self.q1.options.count(), 3)

    def test_delete_question_reindexes_the_rest(self):
        response = self.client.delete(
            f"/api/host/question-sets/{self.question_set.id}/questions/{self.q1.id}",
            **self.headers(),
        )

        self.assertEqual(response.status_code, 204)
        self.q2.refresh_from_db()
        self.assertEqual(self.q2.idx, 0)

    def test_reorder_questions(self):
        response = self.send_json(
            "put",
            f"/api/host/question-sets/{self.question_set.id}/questions/order",
            {"question_ids": [self.q2.id, self.q1.id]},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row["id"] for row in response.json()],
            [self.q2.id, self.q1.id],
        )
        self.q1.refresh_from_db()
        self.q2.refresh_from_db()
        self.assertEqual(self.q1.idx, 1)
        self.assertEqual(self.q2.idx, 0)

    def test_duplicate_question(self):
        response = self.client.post(
            f"/api/host/question-sets/{self.question_set.id}/questions/{self.q1.id}/duplicate",
            **self.headers(),
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertNotEqual(body["id"], self.q1.id)
        self.assertEqual(body["idx"], 2)
        self.assertEqual(len(body["options"]), 2)

    def test_duplicate_question_set(self):
        response = self.client.post(
            f"/api/host/question-sets/{self.question_set.id}/duplicate",
            **self.headers(),
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertNotEqual(body["id"], self.question_set.id)
        self.assertTrue(body["title"].endswith("(copy)"))
        self.assertEqual(len(body["questions"]), 2)

    def test_bulk_replace_questions(self):
        response = self.send_json(
            "put",
            f"/api/host/question-sets/{self.question_set.id}/questions",
            {"questions": [self.question_payload("Only question?")]},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(self.question_set.questions.count(), 1)

    def test_publish_and_unpublish(self):
        published = self.client.post(
            f"/api/host/question-sets/{self.question_set.id}/publish",
            **self.headers(),
        )
        self.assertEqual(published.status_code, 200)
        self.assertEqual(
            published.json()["visibility"], QuestionSetVisibility.PUBLIC
        )

        unpublished = self.client.post(
            f"/api/host/question-sets/{self.question_set.id}/unpublish",
            **self.headers(),
        )
        self.assertEqual(unpublished.status_code, 200)
        self.assertEqual(
            unpublished.json()["visibility"], QuestionSetVisibility.DRAFT
        )

    def test_delete_question_set(self):
        response = self.client.delete(
            f"/api/host/question-sets/{self.question_set.id}",
            **self.headers(),
        )

        self.assertEqual(response.status_code, 204)
        self.assertFalse(
            QuestionSet.objects.filter(id=self.question_set.id).exists()
        )

    def test_single_choice_requires_exactly_one_correct_option(self):
        response = self.send_json(
            "patch",
            f"/api/host/question-sets/{self.question_set.id}/questions/{self.q1.id}",
            self.question_payload(correct_count=2),
        )

        self.assertEqual(response.status_code, 422)

    def test_question_with_answers_can_be_deleted_and_answers_survive(self):
        game = Game.objects.create(
            code="ABC123",
            host=self.host,
            question_set=self.question_set,
            status=GameStatus.FINISHED,
        )
        participant = GameParticipant.objects.create(
            game=game, nickname="guest one", token_hash="guest-hash", score=150
        )
        answer = GameAnswer.objects.create(
            participant=participant,
            question=self.q1,
            elapsed_ms=1000,
            is_correct=True,
            points_awarded=150,
        )

        response = self.client.delete(
            f"/api/host/question-sets/{self.question_set.id}/questions/{self.q1.id}",
            **self.headers(),
        )

        self.assertEqual(response.status_code, 204)
        answer.refresh_from_db()
        self.assertIsNone(answer.question_id)
        self.assertTrue(answer.is_correct)
        results = self.client.get(
            f"/api/host/games/{game.code}/results", **self.headers()
        )
        self.assertEqual(results.status_code, 200)
        self.assertEqual(results.json()["leaderboard"][0]["score"], 150)

    def test_played_question_can_be_edited_keeping_answer_links(self):
        game = Game.objects.create(
            code="ABC124",
            host=self.host,
            question_set=self.question_set,
            status=GameStatus.FINISHED,
        )
        participant = GameParticipant.objects.create(
            game=game, nickname="guest one", token_hash="guest-hash-2"
        )
        chosen = self.q1.options.order_by("idx").first()
        answer = GameAnswer.objects.create(
            participant=participant, question=self.q1, elapsed_ms=1000
        )
        answer.selected_options.set([chosen])

        response = self.send_json(
            "patch",
            f"/api/host/question-sets/{self.question_set.id}/questions/{self.q1.id}",
            {
                "text": "Edited after the game",
                "options": [
                    {"label": "New first", "is_correct": True},
                    {"label": "New second", "is_correct": False},
                ],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["text"], "Edited after the game")
        self.assertEqual(
            [option["label"] for option in response.json()["options"]],
            ["New first", "New second"],
        )
        self.assertEqual(
            list(answer.selected_options.values_list("id", flat=True)),
            [chosen.id],
        )

        reordered = self.send_json(
            "put",
            f"/api/host/question-sets/{self.question_set.id}/questions/order",
            {"question_ids": list(
                reversed(self.question_set.questions.values_list("id", flat=True))
            )},
        )
        self.assertEqual(reordered.status_code, 200)

    def test_cannot_delete_question_set_with_games(self):
        Game.objects.create(
            code="ABC123", host=self.host, question_set=self.question_set
        )

        response = self.client.delete(
            f"/api/host/question-sets/{self.question_set.id}",
            **self.headers(),
        )

        self.assertEqual(response.status_code, 409)


    def test_patch_without_question_type_preserves_it(self):
        self.q1.question_type = QuestionType.MULTIPLE_CHOICE
        self.q1.save(update_fields=["question_type"])

        response = self.send_json(
            "patch",
            f"/api/host/question-sets/{self.question_set.id}/questions/{self.q1.id}",
            {"text": "Only the text changed?"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["question_type"],
            QuestionType.MULTIPLE_CHOICE,
        )
        self.assertEqual(self.q1.options.count(), 2)

    def test_list_and_detail_include_editor_metadata(self):
        listing = self.client.get(
            "/api/host/question-sets", **self.headers()
        )
        row = next(
            item
            for item in listing.json()["items"]
            if item["id"] == self.question_set.id
        )
        self.assertEqual(row["question_count"], 2)

        detail = self.client.get(
            f"/api/host/question-sets/{self.question_set.id}",
            **self.headers(),
        )
        self.assertEqual(detail.status_code, 200)
        self.assertIn("shuffle_questions", detail.json())
        self.assertIn("shuffle_options", detail.json())


class HostGameStatsTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            username="host_user_123",
            password="password123",
            display_name="Host User 123",
        )
        self.host_token = create_host_token(self.host)
        self.question_set = QuestionSet.objects.create(
            author=self.host, title="Stats quiz title"
        )
        self.q1, self.q1_correct, self.q1_wrong = self.make_question(
            0, "First stats question?"
        )
        self.q2, self.q2_correct, self.q2_wrong = self.make_question(
            1, "Second stats question?"
        )
        self.game = Game.objects.create(
            code="STAT01",
            host=self.host,
            question_set=self.question_set,
            status=GameStatus.FINISHED,
            started_at=timezone.now() - timedelta(minutes=10),
            finished_at=timezone.now(),
            question_order=[self.q1.id, self.q2.id],
        )
        self.p1 = GameParticipant.objects.create(
            game=self.game,
            nickname="Ana",
            token_hash="hash-ana",
            score=100,
            streak=1,
        )
        self.p2 = GameParticipant.objects.create(
            game=self.game,
            nickname="Beto",
            token_hash="hash-beto",
            score=200,
            streak=2,
        )
        self.answer(self.p1, self.q1, [self.q1_correct.id], True, 100)
        self.answer(self.p1, self.q2, [self.q2_wrong.id], False, 0)
        self.answer(self.p2, self.q1, [self.q1_correct.id], True, 100)
        self.answer(self.p2, self.q2, [self.q2_correct.id], True, 100)

    def make_question(self, idx, text):
        question = Question.objects.create(
            question_set=self.question_set, idx=idx, text=text
        )
        correct = QuestionOption.objects.create(
            question=question, idx=0, label="Correct", is_correct=True
        )
        wrong = QuestionOption.objects.create(
            question=question, idx=1, label="Wrong", is_correct=False
        )
        return question, correct, wrong

    def answer(self, participant, question, options, is_correct, points):
        answer = GameAnswer.objects.create(
            participant=participant,
            question=question,
            elapsed_ms=1000,
            is_correct=is_correct,
            points_awarded=points,
            streak_after=participant.streak,
        )
        answer.selected_options.set(options)

    def headers(self):
        return {"HTTP_AUTHORIZATION": f"Bearer {self.host_token}"}

    def test_list_games_with_filters_and_pagination(self):
        response = self.client.get(
            "/api/host/games?status=2&page=1&page_size=1", **self.headers()
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["total"], 1)
        self.assertEqual(len(body["items"]), 1)
        self.assertEqual(body["items"][0]["code"], "STAT01")
        self.assertEqual(body["items"][0]["question_count"], 2)
        self.assertEqual(body["items"][0]["participant_count"], 2)

    def test_participants_rank_and_leaderboard_pagination(self):
        participants = self.client.get(
            f"/api/host/games/{self.game.code}/participants", **self.headers()
        )
        self.assertEqual(participants.status_code, 200)
        self.assertEqual(participants.json()[0]["nickname"], "Beto")
        self.assertEqual(participants.json()[0]["rank"], 1)
        self.assertEqual(participants.json()[0]["accuracy"], 1.0)

        leaderboard = self.client.get(
            f"/api/host/games/{self.game.code}/leaderboard?page=1&page_size=1",
            **self.headers(),
        )
        self.assertEqual(leaderboard.status_code, 200)
        self.assertEqual(leaderboard.json()["total"], 2)
        self.assertEqual(len(leaderboard.json()["items"]), 1)

    def test_question_results(self):
        response = self.client.get(
            f"/api/host/games/{self.game.code}/questions/{self.q1.id}/results",
            **self.headers(),
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["total_answers"], 2)
        self.assertEqual(body["correct_count"], 2)
        self.assertEqual(body["accuracy"], 1.0)
        self.assertEqual(
            {option["option_id"]: option["count"] for option in body["options"]},
            {self.q1_correct.id: 2, self.q1_wrong.id: 0},
        )

    def test_game_results(self):
        response = self.client.get(
            f"/api/host/games/{self.game.code}/results", **self.headers()
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["participant_count"], 2)
        self.assertEqual(body["question_count"], 2)
        self.assertEqual(body["total_answers"], 4)
        self.assertEqual(body["accuracy"], 0.75)
        self.assertEqual(body["leaderboard"][0]["nickname"], "Beto")

    def test_close_lobby_game(self):
        game = Game.objects.create(
            code="LOBBY1", host=self.host, question_set=self.question_set
        )

        response = self.client.post(
            f"/api/host/games/{game.code}/close", **self.headers()
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], GameStatus.FINISHED)

    def test_cannot_close_finished_game(self):
        response = self.client.post(
            f"/api/host/games/{self.game.code}/close", **self.headers()
        )

        self.assertEqual(response.status_code, 409)

    def test_delete_game(self):
        response = self.client.delete(
            f"/api/host/games/{self.game.code}", **self.headers()
        )

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Game.objects.filter(code=self.game.code).exists())

    def test_export_csv(self):
        response = self.client.get(
            f"/api/host/games/{self.game.code}/export.csv", **self.headers()
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv")
        self.assertIn("attachment;", response["Content-Disposition"])
        self.assertIn(b"Beto", response.content)


class GuestEndpointsTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            username="host_user_123",
            password="password123",
            display_name="Host User 123",
        )
        self.question_set = QuestionSet.objects.create(
            author=self.host, title="Guest quiz title"
        )
        self.question = Question.objects.create(
            question_set=self.question_set, idx=0, text="Guest question?"
        )
        self.correct = QuestionOption.objects.create(
            question=self.question, idx=0, label="Correct", is_correct=True
        )
        self.wrong = QuestionOption.objects.create(
            question=self.question, idx=1, label="Wrong", is_correct=False
        )
        self.game = Game.objects.create(
            code="GUEST1", host=self.host, question_set=self.question_set
        )
        self.participant, self.token = create_guest(self.game, "Ana")
        self.headers = {"HTTP_AUTHORIZATION": f"Bearer {self.token}"}

    def answer(self):
        answer = GameAnswer.objects.create(
            participant=self.participant,
            question=self.question,
            elapsed_ms=1200,
            is_correct=True,
            points_awarded=100,
            streak_after=1,
        )
        answer.selected_options.set([self.correct])
        self.participant.score = 100
        self.participant.streak = 1
        self.participant.save(update_fields=["score", "streak"])
        return answer

    def test_public_game_info(self):
        response = self.client.get(f"/api/guest/games/{self.game.code}")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["title"], "Guest quiz title")
        self.assertEqual(body["question_count"], 1)
        self.assertTrue(body["can_join"])

    def test_join_returns_metadata_and_rejects_duplicate_nickname(self):
        payload = json.dumps({"nickname": "Beto"})
        joined = self.client.post(
            f"/api/guest/games/{self.game.code}/join",
            data=payload,
            content_type="application/json",
        )
        self.assertEqual(joined.status_code, 200)
        self.assertEqual(joined.json()["game_title"], "Guest quiz title")
        self.assertEqual(joined.json()["question_count"], 1)

        duplicate = self.client.post(
            f"/api/guest/games/{self.game.code}/join",
            data=payload,
            content_type="application/json",
        )
        self.assertEqual(duplicate.status_code, 409)

    def test_state_me_and_summary(self):
        self.answer()
        self.game.status = GameStatus.RUNNING
        self.game.started_at = timezone.now()
        self.game.question_order = [self.question.id]
        self.game.save(update_fields=["status", "started_at", "question_order"])

        state = self.client.get(
            f"/api/guest/games/{self.game.code}/state", **self.headers
        )
        self.assertEqual(state.status_code, 200)
        self.assertEqual(state.json()["rank"], 1)
        self.assertEqual(state.json()["participant_count"], 1)

        me = self.client.get(
            f"/api/guest/games/{self.game.code}/me", **self.headers
        )
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["answered_count"], 1)

        summary = self.client.get(
            f"/api/guest/games/{self.game.code}/summary", **self.headers
        )
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.json()["correct_count"], 1)
        self.assertEqual(summary.json()["accuracy"], 1.0)

    def test_answer_result_reveals_correct_options_only_when_finished(self):
        self.answer()
        url = f"/api/guest/games/{self.game.code}/answers/{self.question.id}"

        hidden = self.client.get(url, **self.headers)
        self.assertEqual(hidden.status_code, 200)
        self.assertIsNone(hidden.json()["correct_option_ids"])

        self.game.status = GameStatus.FINISHED
        self.game.save(update_fields=["status"])

        revealed = self.client.get(url, **self.headers)
        self.assertEqual(revealed.status_code, 200)
        self.assertEqual(
            revealed.json()["correct_option_ids"], [self.correct.id]
        )

    def test_leave_only_works_in_lobby(self):
        response = self.client.post(
            f"/api/guest/games/{self.game.code}/leave", **self.headers
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            GameParticipant.objects.filter(id=self.participant.id).exists()
        )

    def test_participants_and_leaderboard_include_rank(self):
        self.answer()
        create_guest(self.game, "Beto")

        participants = self.client.get(
            f"/api/guest/games/{self.game.code}/participants", **self.headers
        )
        self.assertEqual(participants.status_code, 200)
        self.assertEqual(len(participants.json()), 2)
        self.assertEqual(participants.json()[0]["nickname"], "Ana")
        self.assertEqual(participants.json()[0]["rank"], 1)

        leaderboard = self.client.get(
            f"/api/guest/games/{self.game.code}/leaderboard", **self.headers
        )
        self.assertEqual(leaderboard.status_code, 200)
        self.assertEqual(leaderboard.json()["items"][0]["answered_count"], 1)
        self.assertEqual(leaderboard.json()["items"][0]["accuracy"], 1.0)


class DiscoveryAndPaginationTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            username="host_user_123",
            password="password123",
            display_name="Host User 123",
        )
        self.host_token = create_host_token(self.host)
        self.alpha = QuestionSet.objects.create(
            author=self.host,
            title="Alpha public quiz",
            visibility=QuestionSetVisibility.PUBLIC,
        )
        self.beta = QuestionSet.objects.create(
            author=self.host,
            title="Beta public quiz",
            visibility=QuestionSetVisibility.PUBLIC,
        )
        self.draft = QuestionSet.objects.create(
            author=self.host,
            title="Draft private quiz",
            visibility=QuestionSetVisibility.DRAFT,
        )

    def headers(self):
        return {"HTTP_AUTHORIZATION": f"Bearer {self.host_token}"}

    def test_list_question_sets_is_paginated(self):
        response = self.client.get(
            "/api/host/question-sets?page=1&page_size=1", **self.headers()
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["total"], 3)
        self.assertEqual(len(body["items"]), 1)
        self.assertEqual(body["page"], 1)

    def test_discover_supports_search_and_sort(self):
        response = self.client.get(
            "/api/host/question-sets/discover?q=alpha&sort=title", **self.headers()
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["total"], 1)
        self.assertEqual(body["items"][0]["id"], self.alpha.id)

    def test_public_question_set_detail_hides_correctness(self):
        question = Question.objects.create(
            question_set=self.alpha, idx=0, text="Public question?"
        )
        QuestionOption.objects.create(
            question=question, idx=0, label="Correct", is_correct=True
        )
        QuestionOption.objects.create(
            question=question, idx=1, label="Wrong", is_correct=False
        )

        response = self.client.get(f"/api/public/question-sets/{self.alpha.id}")

        self.assertEqual(response.status_code, 200)
        options = response.json()["questions"][0]["options"]
        self.assertEqual(len(options), 2)
        self.assertNotIn("is_correct", options[0])

    def test_private_question_set_is_not_public(self):
        response = self.client.get(f"/api/public/question-sets/{self.draft.id}")

        self.assertEqual(response.status_code, 404)


class LiveGameTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            username="host_user_123",
            password="password123",
            display_name="Host User 123",
        )
        self.host_token = create_host_token(self.host)
        self.question_set = QuestionSet.objects.create(
            author=self.host, title="Live quiz title"
        )
        self.q1 = self.make_question(0, "First live question?")
        self.q2 = self.make_question(1, "Second live question?")
        self.game = Game.objects.create(
            code="123456", host=self.host, question_set=self.question_set
        )
        game_state_store.delete(self.game.code)
        self.participant, self.guest_token = create_guest(
            self.game, "Ana"
        )

    def make_question(self, idx, text):
        question = Question.objects.create(
            question_set=self.question_set, idx=idx, text=text
        )
        QuestionOption.objects.create(
            question=question, idx=0, label="Correct", is_correct=True
        )
        QuestionOption.objects.create(
            question=question, idx=1, label="Wrong", is_correct=False
        )
        return question

    def host_headers(self):
        return {"HTTP_AUTHORIZATION": f"Bearer {self.host_token}"}

    def guest_headers(self):
        return {"HTTP_AUTHORIZATION": f"Bearer {self.guest_token}"}

    def start(self):
        response = self.client.post(
            f"/api/host/games/{self.game.code}/start", **self.host_headers()
        )
        self.assertEqual(response.status_code, 200)

    def test_start_opens_first_question_for_host_and_guest(self):
        self.start()

        host_state = self.client.get(
            f"/api/host/games/{self.game.code}", **self.host_headers()
        )
        self.assertEqual(host_state.status_code, 200)
        self.assertEqual(host_state.json()["phase"], "question")
        self.assertEqual(host_state.json()["current_index"], 0)
        self.assertEqual(
            host_state.json()["current_question"]["id"], self.q1.id
        )
        self.assertIn(
            "is_correct",
            host_state.json()["current_question"]["options"][0],
        )

        guest_state = self.client.get(
            f"/api/guest/games/{self.game.code}/state", **self.guest_headers()
        )
        self.assertEqual(guest_state.status_code, 200)
        self.assertEqual(guest_state.json()["phase"], "question")
        self.assertIsNotNone(guest_state.json()["deadline"])

    def test_next_close_reveal_and_finish(self):
        self.start()

        next_response = self.client.post(
            f"/api/host/games/{self.game.code}/next", **self.host_headers()
        )
        self.assertEqual(next_response.status_code, 200)
        self.assertEqual(next_response.json()["current_index"], 1)

        no_more = self.client.post(
            f"/api/host/games/{self.game.code}/next", **self.host_headers()
        )
        self.assertEqual(no_more.status_code, 409)

        closed = self.client.post(
            f"/api/host/games/{self.game.code}/questions/{self.q2.id}/close",
            **self.host_headers(),
        )
        self.assertEqual(closed.status_code, 200)
        self.assertEqual(closed.json()["phase"], "closed")

        revealed = self.client.post(
            f"/api/host/games/{self.game.code}/questions/{self.q2.id}/reveal",
            **self.host_headers(),
        )
        self.assertEqual(revealed.status_code, 200)
        self.assertEqual(
            len(revealed.json()["correct_option_ids"]), 1
        )

        finished = self.client.post(
            f"/api/host/games/{self.game.code}/finish", **self.host_headers()
        )
        self.assertEqual(finished.status_code, 200)

        host_state = self.client.get(
            f"/api/host/games/{self.game.code}", **self.host_headers()
        )
        self.assertEqual(host_state.json()["phase"], "finished")

    def answer_as(self, token, question, correct=True):
        option = question.options.get(is_correct=correct)
        return self.client.post(
            f"/api/guest/games/{self.game.code}/answers",
            data=json.dumps(
                {"question_id": question.id, "option_ids": [option.id]}
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )

    def host_state(self):
        return self.client.get(
            f"/api/host/games/{self.game.code}", **self.host_headers()
        ).json()

    def test_question_is_revealed_when_everyone_answered(self):
        _, ben_token = create_guest(self.game, "Ben")
        self.start()

        self.assertEqual(self.answer_as(self.guest_token, self.q1).status_code, 200)
        self.assertEqual(self.host_state()["phase"], "question")

        self.assertEqual(
            self.answer_as(ben_token, self.q1, correct=False).status_code, 200
        )
        state = self.host_state()
        self.assertEqual(state["phase"], "reveal")
        self.assertTrue(state["revealed"])
        self.assertIsNotNone(state["question_closed_at"])

    def test_inactive_player_does_not_hold_the_question_open(self):
        ben, _ = create_guest(self.game, "Ben")
        self.start()
        self.answer_as(self.guest_token, self.q1)
        self.assertEqual(self.host_state()["phase"], "question")

        # Ben stopped pinging, but not long enough yet.
        ben.last_seen_at = timezone.now() - timedelta(seconds=10)
        ben.save(update_fields=["last_seen_at"])
        process_inactive_players()
        self.assertEqual(self.host_state()["phase"], "question")

        # Past GUEST_INACTIVE_SECONDS he no longer counts.
        ben.last_seen_at = timezone.now() - timedelta(seconds=25)
        ben.save(update_fields=["last_seen_at"])
        process_inactive_players()
        state = self.host_state()
        self.assertEqual(state["phase"], "reveal")
        self.assertFalse(
            next(r for r in state["leaderboard"] if r["nickname"] == "Ben")[
                "connected"
            ]
        )

    def test_no_answers_never_closes_early(self):
        ben, _ = create_guest(self.game, "Ben")
        self.start()
        for participant in (self.participant, ben):
            participant.last_seen_at = timezone.now() - timedelta(minutes=5)
            participant.save(update_fields=["last_seen_at"])
        process_inactive_players()
        self.assertEqual(self.host_state()["phase"], "question")

    def test_leaving_player_can_complete_the_answers(self):
        _, ben_token = create_guest(self.game, "Ben")
        self.start()
        self.answer_as(self.guest_token, self.q1)
        self.assertEqual(self.host_state()["phase"], "question")

        left = self.client.post(
            f"/api/guest/games/{self.game.code}/leave",
            HTTP_AUTHORIZATION=f"Bearer {ben_token}",
        )
        self.assertEqual(left.status_code, 200)
        self.assertEqual(self.host_state()["phase"], "reveal")

    def test_points_go_from_base_points_down_to_half(self):
        from api.services import calculate_result

        self.game.base_points = 1000
        options = list(self.q1.options.all())
        correct = {o.id for o in options if o.is_correct}
        limit_ms = self.q1.time_limit_seconds * 1000

        def points(elapsed_ms):
            return calculate_result(
                options, correct, self.game, self.q1, elapsed_ms, 3
            )[1]

        self.assertEqual(points(0), 1000)
        self.assertEqual(points(limit_ms // 2), 750)
        self.assertEqual(points(limit_ms), 500)
        self.assertEqual(points(limit_ms * 3), 500)
        wrong = {o.id for o in options if not o.is_correct}
        self.assertEqual(
            calculate_result(options, wrong, self.game, self.q1, 0, 3)[1], 0
        )

    def test_new_games_give_up_to_1000_points(self):
        self.assertEqual(self.question_set.base_points, 1000)
        self.assertEqual(self.host_state()["base_points"], 1000)

    def test_state_says_when_the_room_was_cancelled(self):
        self.start()
        self.assertFalse(self.host_state()["cancelled"])
        closed = self.client.post(
            f"/api/host/games/{self.game.code}/close", **self.host_headers()
        )
        self.assertEqual(closed.status_code, 200)
        state = self.host_state()
        self.assertEqual(state["phase"], "finished")
        self.assertTrue(state["cancelled"])

        # Rebuilt from the database (e.g. after a restart) it is still known.
        game_state_store.delete(self.game.code)
        self.assertTrue(self.host_state()["cancelled"])

    def test_finished_game_is_not_cancelled(self):
        self.start()
        self.client.post(
            f"/api/host/games/{self.game.code}/finish", **self.host_headers()
        )
        self.assertFalse(self.host_state()["cancelled"])

    def test_leaderboard_event_rows_skip_players_who_left(self):
        from api.realtime import live_leaderboard

        ben, ben_token = create_guest(self.game, "Ben")
        self.start()
        self.answer_as(ben_token, self.q1)
        ben.refresh_from_db()
        ben.abandoned_at = timezone.now()
        ben.save(update_fields=["abandoned_at"])
        self.client.post(
            f"/api/host/games/{self.game.code}/next", **self.host_headers()
        )
        rows = live_leaderboard(self.game)
        self.assertEqual([r["nickname"] for r in rows], ["Ana"])
        self.assertEqual(rows[0]["previous_rank"], 1)

    def test_guest_current_question_hides_correctness(self):
        self.start()

        response = self.client.get(
            f"/api/guest/games/{self.game.code}/questions/current",
            **self.guest_headers(),
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["id"], self.q1.id)
        self.assertIsNotNone(body["deadline"])
        self.assertNotIn("is_correct", body["options"][0])

    def test_answers_are_rejected_after_close(self):
        self.start()
        self.client.post(
            f"/api/host/games/{self.game.code}/questions/{self.q1.id}/close",
            **self.host_headers(),
        )

        response = self.client.post(
            f"/api/guest/games/{self.game.code}/answers",
            data=json.dumps(
                {
                    "question_id": self.q1.id,
                    "option_ids": [
                        self.q1.options.get(is_correct=True).id
                    ],
                }
            ),
            content_type="application/json",
            **self.guest_headers(),
        )

        self.assertEqual(response.status_code, 409)

    def answer_current(self):
        return self.client.post(
            f"/api/guest/games/{self.game.code}/answers",
            data=json.dumps(
                {
                    "question_id": self.q1.id,
                    "option_ids": [
                        self.q1.options.get(is_correct=True).id
                    ],
                }
            ),
            content_type="application/json",
            **self.guest_headers(),
        )

    def test_state_has_server_time_and_answer_flags(self):
        self.start()

        before = self.client.get(
            f"/api/guest/games/{self.game.code}/state", **self.guest_headers()
        )
        self.assertEqual(before.status_code, 200)
        self.assertIsNotNone(before.json()["server_time"])
        self.assertIsNotNone(before.json()["remaining_ms"])
        self.assertTrue(before.json()["can_answer"])
        self.assertFalse(before.json()["is_answered_current"])

        self.assertEqual(self.answer_current().status_code, 200)

        after = self.client.get(
            f"/api/guest/games/{self.game.code}/state", **self.guest_headers()
        )
        self.assertFalse(after.json()["can_answer"])
        self.assertTrue(after.json()["is_answered_current"])

    def test_host_state_includes_current_question_stats(self):
        self.start()
        self.answer_current()

        response = self.client.get(
            f"/api/host/games/{self.game.code}", **self.host_headers()
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["answered_count"], 1)
        self.assertEqual(len(response.json()["option_counts"]), 2)
        self.assertEqual(
            sum(
                option["count"]
                for option in response.json()["option_counts"]
            ),
            1,
        )

    def test_question_auto_closes_at_deadline(self):
        self.start()
        state = game_state_store.get(self.game.code)
        state.deadline = timezone.now() - timedelta(seconds=1)

        process_expired_questions()

        state = game_state_store.get(self.game.code)
        self.assertEqual(state.phase, "reveal")
        self.assertTrue(state.revealed)
        self.assertIsNotNone(state.question_closed_at)

    def test_close_in_lobby_marks_game_cancelled(self):
        game = Game.objects.create(
            code="654321",
            host=self.host,
            question_set=self.question_set,
        )

        response = self.client.post(
            f"/api/host/games/{game.code}/close", **self.host_headers()
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.json()["cancelled_at"])

    def test_leave_running_marks_participant_abandoned(self):
        self.start()
        self.answer_current()

        response = self.client.post(
            f"/api/guest/games/{self.game.code}/leave",
            **self.guest_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.participant.refresh_from_db()
        self.assertIsNotNone(self.participant.abandoned_at)

        host_state = self.client.get(
            f"/api/host/games/{self.game.code}", **self.host_headers()
        )
        self.assertEqual(host_state.json()["participant_count"], 0)

        blocked = self.answer_current()
        self.assertEqual(blocked.status_code, 409)

    def test_leaderboard_has_previous_rank_after_next(self):
        self.start()
        self.answer_current()
        self.client.post(
            f"/api/host/games/{self.game.code}/next", **self.host_headers()
        )

        response = self.client.get(
            f"/api/host/games/{self.game.code}/leaderboard",
            **self.host_headers(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["items"][0]["previous_rank"], 1)
        self.assertTrue(response.json()["items"][0]["connected"])


class AuthEndpointTests(TestCase):
    def post_json(self, path, payload):
        return self.client.post(
            path, data=json.dumps(payload), content_type="application/json"
        )

    def bearer(self, token):
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def test_register_returns_token_and_user(self):
        response = self.post_json(
            "/api/auth/register",
            {
                "username": "teacher_user_123",
                "display_name": "Teacher User 123",
                "password": "Sup3rSecret!2026",
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["token"])
        self.assertEqual(body["user"]["username"], "teacher_user_123")

        me = self.client.get("/api/auth/me", **self.bearer(body["token"]))
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["display_name"], "Teacher User 123")

    def test_login_returns_token(self):
        User.objects.create_user(
            username="teacher_user_123",
            display_name="Teacher User 123",
            password="Sup3rSecret!2026",
        )

        response = self.post_json(
            "/api/auth/login",
            {"username": "teacher_user_123", "password": "Sup3rSecret!2026"},
        )

        self.assertEqual(response.status_code, 200)
        token = response.json()["token"]
        me = self.client.get("/api/auth/me", **self.bearer(token))
        self.assertEqual(me.status_code, 200)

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

    def test_me_requires_token(self):
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_logout_revokes_token(self):
        User.objects.create_user(
            username="teacher_user_123",
            display_name="Teacher User 123",
            password="Sup3rSecret!2026",
        )
        logged_in = self.post_json(
            "/api/auth/login",
            {"username": "teacher_user_123", "password": "Sup3rSecret!2026"},
        )
        token = logged_in.json()["token"]

        self.assertEqual(
            self.client.get("/api/auth/me", **self.bearer(token)).status_code, 200
        )
        logged_out = self.client.post(
            "/api/auth/logout", **self.bearer(token)
        )
        self.assertEqual(logged_out.status_code, 200)
        self.assertEqual(
            self.client.get("/api/auth/me", **self.bearer(token)).status_code, 401
        )

    def test_duplicate_register_is_rejected(self):
        payload = {
            "username": "teacher_user_123",
            "display_name": "Teacher User 123",
            "password": "Sup3rSecret!2026",
        }
        self.assertEqual(
            self.post_json("/api/auth/register", payload).status_code, 200
        )
        self.assertEqual(
            self.post_json("/api/auth/register", payload).status_code, 409
        )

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

    def test_expired_token_is_rejected(self):
        user = User.objects.create_user(
            username="teacher_user_123",
            display_name="Teacher User 123",
            password="Sup3rSecret!2026",
        )
        token = create_host_token(user)
        HostToken.objects.filter(user=user).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )

        response = self.client.get("/api/auth/me", **self.bearer(token))

        self.assertEqual(response.status_code, 401)

    def test_token_is_stored_hashed(self):
        user = User.objects.create_user(
            username="teacher_user_123",
            display_name="Teacher User 123",
            password="Sup3rSecret!2026",
        )
        token = create_host_token(user)

        host_token = HostToken.objects.get(user=user)

        self.assertNotEqual(host_token.token_hash, token)

    def test_update_me_changes_profile(self):
        user = User.objects.create_user(
            username="teacher_user_123",
            display_name="Teacher User 123",
            password="Sup3rSecret!2026",
        )
        token = create_host_token(user)

        response = self.client.patch(
            "/api/auth/me",
            data=json.dumps(
                {
                    "username": "teacher_updated",
                    "display_name": "Teacher Updated",
                }
            ),
            content_type="application/json",
            **self.bearer(token),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["username"], "teacher_updated")
        self.assertEqual(response.json()["display_name"], "Teacher Updated")

    def test_update_me_rejects_duplicate_username(self):
        User.objects.create_user(
            username="taken_user",
            display_name="Taken User 123",
            password="Sup3rSecret!2026",
        )
        user = User.objects.create_user(
            username="teacher_user_123",
            display_name="Teacher User 123",
            password="Sup3rSecret!2026",
        )
        token = create_host_token(user)

        response = self.client.patch(
            "/api/auth/me",
            data=json.dumps({"username": "taken_user"}),
            content_type="application/json",
            **self.bearer(token),
        )

        self.assertEqual(response.status_code, 409)

    def test_change_password(self):
        user = User.objects.create_user(
            username="teacher_user_123",
            display_name="Teacher User 123",
            password="Sup3rSecret!2026",
        )
        token = create_host_token(user)

        response = self.client.post(
            "/api/auth/change-password",
            data=json.dumps(
                {
                    "current_password": "Sup3rSecret!2026",
                    "new_password": "N3wSecret!2026",
                }
            ),
            content_type="application/json",
            **self.bearer(token),
        )

        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.check_password("N3wSecret!2026"))

    def test_change_password_rejects_wrong_current_password(self):
        user = User.objects.create_user(
            username="teacher_user_123",
            display_name="Teacher User 123",
            password="Sup3rSecret!2026",
        )
        token = create_host_token(user)

        response = self.client.post(
            "/api/auth/change-password",
            data=json.dumps(
                {
                    "current_password": "wrong-password",
                    "new_password": "N3wSecret!2026",
                }
            ),
            content_type="application/json",
            **self.bearer(token),
        )

        self.assertEqual(response.status_code, 401)

    def test_refresh_rotates_token(self):
        user = User.objects.create_user(
            username="teacher_user_123",
            display_name="Teacher User 123",
            password="Sup3rSecret!2026",
        )
        old_token = create_host_token(user)

        response = self.client.post(
            "/api/auth/refresh", **self.bearer(old_token)
        )

        self.assertEqual(response.status_code, 200)
        new_token = response.json()["token"]
        self.assertNotEqual(new_token, old_token)
        self.assertEqual(
            self.client.get("/api/auth/me", **self.bearer(old_token)).status_code,
            401,
        )
        self.assertEqual(
            self.client.get("/api/auth/me", **self.bearer(new_token)).status_code,
            200,
        )

    def test_delete_me_deactivates_and_revokes_tokens(self):
        user = User.objects.create_user(
            username="teacher_user_123",
            display_name="Teacher User 123",
            password="Sup3rSecret!2026",
        )
        token = create_host_token(user)

        response = self.client.delete("/api/auth/me", **self.bearer(token))

        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertEqual(
            self.client.get("/api/auth/me", **self.bearer(token)).status_code,
            401,
        )


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class PersistenceFieldsTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_dir, ignore_errors=True)
        media_override = override_settings(MEDIA_ROOT=self.media_dir)
        media_override.enable()
        self.addCleanup(media_override.disable)

        self.host = User.objects.create_user(
            username="host_user_123",
            password="password123",
            display_name="Host User 123",
        )
        self.host_token = create_host_token(self.host)
        self.question_set = QuestionSet.objects.create(
            author=self.host, title="Persistence quiz title"
        )
        self.question = Question.objects.create(
            question_set=self.question_set, idx=0, text="What is 2 + 2?"
        )
        QuestionOption.objects.create(
            question=self.question, idx=0, label="4", is_correct=True
        )
        QuestionOption.objects.create(question=self.question, idx=1, label="5")

    def host_headers(self):
        return {"HTTP_AUTHORIZATION": f"Bearer {self.host_token}"}

    def image_path(self):
        return (
            f"/api/host/question-sets/{self.question_set.id}"
            f"/questions/{self.question.id}/image"
        )

    def upload(self, content, name="cover.png"):
        return self.client.post(
            self.image_path(),
            {"image": SimpleUploadedFile(name, content)},
            **self.host_headers(),
        )

    def test_subject_and_description_round_trip(self):
        created = self.client.post(
            "/api/host/question-sets",
            data=json.dumps(
                {
                    "title": "Fotosíntesis básica",
                    "subject": "Biología",
                    "description": "Repaso para 2.º de secundaria",
                }
            ),
            content_type="application/json",
            **self.host_headers(),
        )
        self.assertEqual(created.status_code, 200)
        body = created.json()
        self.assertEqual(body["subject"], "Biología")
        self.assertEqual(body["description"], "Repaso para 2.º de secundaria")

        updated = self.client.patch(
            f"/api/host/question-sets/{body['id']}",
            data=json.dumps({"subject": "Ciencias", "description": ""}),
            content_type="application/json",
            **self.host_headers(),
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["subject"], "Ciencias")
        self.assertEqual(updated.json()["description"], "")

        detail = self.client.get(
            f"/api/host/question-sets/{body['id']}", **self.host_headers()
        ).json()
        self.assertEqual(detail["subject"], "Ciencias")

        duplicate = self.client.post(
            f"/api/host/question-sets/{body['id']}/duplicate",
            **self.host_headers(),
        ).json()
        self.assertEqual(duplicate["subject"], "Ciencias")

    def test_subject_length_is_validated(self):
        response = self.client.patch(
            f"/api/host/question-sets/{self.question_set.id}",
            data=json.dumps({"subject": "x" * 81}),
            content_type="application/json",
            **self.host_headers(),
        )
        self.assertEqual(response.status_code, 422)

    def test_question_image_upload_replace_and_delete(self):
        uploaded = self.upload(PNG_BYTES)
        self.assertEqual(uploaded.status_code, 200)
        first_url = uploaded.json()["image_url"]
        self.assertTrue(first_url.startswith("/api/public/images/"))
        self.question.refresh_from_db()
        first_key = self.question.image_id
        stored = StoredImage.objects.get(pk=first_key)
        self.assertEqual(bytes(stored.data), PNG_BYTES)
        self.assertEqual(stored.content_type, "image/png")

        served = self.client.get(first_url)
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served["Content-Type"], "image/png")
        self.assertEqual(served.content, PNG_BYTES)
        self.assertIn("immutable", served["Cache-Control"])

        detail = self.client.get(
            f"/api/host/question-sets/{self.question_set.id}",
            **self.host_headers(),
        ).json()
        self.assertEqual(detail["questions"][0]["image_url"], first_url)

        replaced = self.upload(b"GIF89a" + b"\x00" * 32, name="x.png")
        self.assertNotEqual(replaced.json()["image_url"], first_url)
        self.assertFalse(StoredImage.objects.filter(pk=first_key).exists())
        self.assertEqual(self.client.get(first_url).status_code, 404)
        self.assertEqual(
            self.client.get(replaced.json()["image_url"])["Content-Type"],
            "image/gif",
        )

        removed = self.client.delete(self.image_path(), **self.host_headers())
        self.assertEqual(removed.status_code, 200)
        self.assertIsNone(removed.json()["image_url"])
        self.assertEqual(StoredImage.objects.count(), 0)

    def test_question_image_rejects_non_images_and_large_files(self):
        self.assertEqual(self.upload(b"%PDF-1.7 not an image").status_code, 415)
        with override_settings(QUESTION_IMAGE_MAX_BYTES=10):
            self.assertEqual(self.upload(PNG_BYTES).status_code, 413)
        self.question.refresh_from_db()
        self.assertIsNone(self.question.image_id)
        self.assertEqual(StoredImage.objects.count(), 0)

    def test_question_image_can_change_after_the_set_was_played(self):
        Game.objects.create(
            code="123456",
            host=self.host,
            question_set=self.question_set,
            status=GameStatus.FINISHED,
        )
        self.assertEqual(self.upload(PNG_BYTES).status_code, 200)

    def test_duplicated_question_gets_its_own_image_copy(self):
        self.upload(PNG_BYTES)
        duplicate = self.client.post(
            f"{self.image_path().removesuffix('/image')}/duplicate",
            **self.host_headers(),
        ).json()
        self.question.refresh_from_db()
        original_key = self.question.image_id
        self.assertTrue(duplicate["image_url"].startswith("/api/public/images/"))
        self.assertNotIn(original_key, duplicate["image_url"])

        response = self.client.delete(
            f"/api/host/question-sets/{self.question_set.id}"
            f"/questions/{duplicate['id']}",
            **self.host_headers(),
        )
        self.assertEqual(response.status_code, 204)
        self.assertTrue(StoredImage.objects.filter(pk=original_key).exists())
        self.assertEqual(StoredImage.objects.count(), 1)

    def test_deleting_the_set_deletes_its_images(self):
        self.upload(PNG_BYTES)
        response = self.client.delete(
            f"/api/host/question-sets/{self.question_set.id}",
            **self.host_headers(),
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(StoredImage.objects.count(), 0)

    def test_unknown_image_key_is_404(self):
        self.assertEqual(
            self.client.get("/api/public/images/doesnotexist").status_code, 404
        )

    def test_guest_avatar_color_is_saved_and_listed(self):
        game = Game.objects.create(
            code="654321", host=self.host, question_set=self.question_set
        )
        joined = self.client.post(
            f"/api/guest/games/{game.code}/join",
            data=json.dumps({"nickname": "Rayo", "avatar_color": "#005CBC"}),
            content_type="application/json",
        )
        self.assertEqual(joined.status_code, 200)
        self.assertEqual(joined.json()["avatar_color"], "#005cbc")
        token = joined.json()["token"]

        default = self.client.post(
            f"/api/guest/games/{game.code}/join",
            data=json.dumps({"nickname": "Sin color"}),
            content_type="application/json",
        )
        self.assertEqual(default.json()["avatar_color"], "#46178f")

        invalid = self.client.post(
            f"/api/guest/games/{game.code}/join",
            data=json.dumps({"nickname": "Malo", "avatar_color": "red"}),
            content_type="application/json",
        )
        self.assertEqual(invalid.status_code, 422)

        rows = self.client.get(
            f"/api/host/games/{game.code}/participants", **self.host_headers()
        ).json()
        colors = {row["nickname"]: row["avatar_color"] for row in rows}
        self.assertEqual(colors, {"Rayo": "#005cbc", "Sin color": "#46178f"})

        me = self.client.get(
            f"/api/guest/games/{game.code}/me",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        ).json()
        self.assertEqual(me["avatar_color"], "#005cbc")

    def test_game_history_rows_include_accuracy(self):
        game = Game.objects.create(
            code="111222",
            host=self.host,
            question_set=self.question_set,
            status=GameStatus.FINISHED,
        )
        options = list(self.question.options.all())
        for nickname, correct in (("Ana", True), ("Beto", True), ("Caro", False)):
            participant, _ = create_guest(game, nickname)
            answer = GameAnswer.objects.create(
                participant=participant,
                question=self.question,
                elapsed_ms=1000,
                is_correct=correct,
            )
            answer.selected_options.set([options[0 if correct else 1]])
        Game.objects.create(
            code="333444", host=self.host, question_set=self.question_set
        )

        rows = self.client.get(
            "/api/host/games?status=2", **self.host_headers()
        ).json()["items"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["participant_count"], 3)
        self.assertEqual(rows[0]["question_count"], 1)
        self.assertAlmostEqual(rows[0]["accuracy"], 2 / 3)

        lobby = self.client.get(
            "/api/host/games?status=0", **self.host_headers()
        ).json()["items"]
        self.assertEqual(lobby[0]["accuracy"], 0.0)

    def test_game_history_is_newest_first(self):
        codes = ["100001", "100002", "100003"]
        for code in codes:
            Game.objects.create(
                code=code,
                host=self.host,
                question_set=self.question_set,
                status=GameStatus.FINISHED,
            )

        rows = self.client.get(
            "/api/host/games?status=2", **self.host_headers()
        ).json()["items"]
        self.assertEqual([row["code"] for row in rows], codes[::-1])

    def test_nickname_uniqueness_ignores_case_with_accents(self):
        game = Game.objects.create(
            code="555666", host=self.host, question_set=self.question_set
        )
        first = self.client.post(
            f"/api/guest/games/{game.code}/join",
            data=json.dumps({"nickname": "Lucía"}),
            content_type="application/json",
        )
        self.assertEqual(first.status_code, 200)
        for nickname in ("LUCÍA", "lucía", " Lucía "):
            again = self.client.post(
                f"/api/guest/games/{game.code}/join",
                data=json.dumps({"nickname": nickname}),
                content_type="application/json",
            )
            self.assertEqual(again.status_code, 409, nickname)
