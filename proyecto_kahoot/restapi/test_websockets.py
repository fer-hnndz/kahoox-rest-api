from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.test import TransactionTestCase

from backend.asgi import application
from restapi.guest_auth import create_guest
from restapi.host_auth import create_host_token
from restapi.models import Game, QuestionSet, User


class WebSocketTests(TransactionTestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            username="host_user_123",
            password="password123",
            display_name="Host User 123",
        )
        self.host_token = create_host_token(self.host)
        question_set = QuestionSet.objects.create(
            author=self.host, title="WebSocket quiz title"
        )
        self.game = Game.objects.create(
            code="654321", host=self.host, question_set=question_set
        )
        self.participant, self.guest_token = create_guest(
            self.game, "Ana"
        )

    def test_guest_authenticates_and_receives_events(self):
        async_to_sync(self._guest_flow)()

    async def _guest_flow(self):
        communicator = WebsocketCommunicator(
            application,
            f"/ws/guest/games/{self.game.code}/",
            headers=[(b"origin", b"http://localhost")],
        )
        connected, _ = await communicator.connect()
        self.assertTrue(connected)

        hello = await communicator.receive_json_from()
        self.assertEqual(hello["event"], "auth_required")

        await communicator.send_json_to(
            {"type": "auth", "token": self.guest_token}
        )
        snapshot = await communicator.receive_json_from()
        self.assertEqual(snapshot["event"], "snapshot")
        self.assertEqual(snapshot["data"]["game_title"], "WebSocket quiz title")

        await get_channel_layer().group_send(
            f"game_{self.game.code}_guest",
            {
                "type": "game.event",
                "event": "question_opened",
                "data": {"index": 0},
            },
        )
        event = await communicator.receive_json_from()
        self.assertEqual(event["event"], "question_opened")
        self.assertEqual(event["data"]["index"], 0)

        await communicator.disconnect()

    def test_host_authenticates(self):
        async_to_sync(self._host_flow)()

    async def _host_flow(self):
        communicator = WebsocketCommunicator(
            application,
            f"/ws/host/games/{self.game.code}/",
            headers=[(b"origin", b"http://localhost")],
        )
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        await communicator.receive_json_from()
        await communicator.send_json_to(
            {"type": "auth", "token": self.host_token}
        )
        snapshot = await communicator.receive_json_from()
        self.assertEqual(snapshot["event"], "snapshot")
        self.assertEqual(snapshot["data"]["code"], self.game.code)
        await communicator.disconnect()

    def test_invalid_token_closes_connection(self):
        async_to_sync(self._invalid_flow)()

    async def _invalid_flow(self):
        communicator = WebsocketCommunicator(
            application,
            f"/ws/guest/games/{self.game.code}/",
            headers=[(b"origin", b"http://localhost")],
        )
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        await communicator.receive_json_from()
        await communicator.send_json_to(
            {"type": "auth", "token": "not-a-real-token"}
        )
        output = await communicator.receive_output()
        self.assertEqual(output["type"], "websocket.close")
        self.assertEqual(output["code"], 4401)
