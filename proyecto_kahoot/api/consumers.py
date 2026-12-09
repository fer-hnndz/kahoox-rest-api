import asyncio
import hashlib
from datetime import timedelta

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.utils import timezone

from restapi.guest_auth import participant_for_token
from restapi.models import Game, GameParticipant, HostToken

from .realtime import guest_group, guest_snapshot, host_game_state, host_group


class BaseGameConsumer(AsyncJsonWebsocketConsumer):
    group_builder = None
    auth_timeout_seconds = 5

    async def connect(self):
        self.game_code = self.scope["url_route"]["kwargs"]["game_code"]
        self.group_name = self.group_builder(self.game_code)
        self.authenticated = False
        self.auth_task = asyncio.create_task(self._close_if_unauthenticated())
        await self.accept()
        await self.send_json(
            {
                "event": "auth_required",
                "data": {"timeout_seconds": self.auth_timeout_seconds},
            }
        )

    async def _close_if_unauthenticated(self):
        await asyncio.sleep(self.auth_timeout_seconds)
        if not self.authenticated:
            await self.close(code=4401)

    async def disconnect(self, close_code):
        if getattr(self, "auth_task", None):
            self.auth_task.cancel()
        if self.authenticated:
            await self.channel_layer.group_discard(
                self.group_name, self.channel_name
            )
        if self.authenticated and hasattr(self, "participant_id"):
            asyncio.create_task(self._participant_left_after_grace())

    async def _participant_left_after_grace(self):
        await asyncio.sleep(10)
        data = await self.participant_left_payload()
        if not data:
            return
        for group in (host_group(self.game_code), guest_group(self.game_code)):
            await self.channel_layer.group_send(
                group,
                {
                    "type": "game.event",
                    "event": "participant_left",
                    "data": data,
                },
            )

    async def participant_left_payload(self):
        return None

    async def receive_json(self, content, **kwargs):
        if not self.authenticated:
            if content.get("type") != "auth":
                await self.close(code=4401)
                return

            if not await self.authenticate(content.get("token", "")):
                await self.close(code=4401)
                return

            self.authenticated = True
            if self.auth_task:
                self.auth_task.cancel()
            await self.channel_layer.group_add(
                self.group_name, self.channel_name
            )
            await self.send_json(
                {"event": "snapshot", "data": await self.snapshot()}
            )
            return

        if content.get("type") == "ping":
            await self.touch()
            await self.send_json({"event": "pong", "data": {}})

    async def game_event(self, event):
        await self.send_json(
            {"event": event["event"], "data": event["data"]}
        )

    async def authenticate(self, token):
        raise NotImplementedError

    async def snapshot(self):
        raise NotImplementedError

    async def touch(self):
        return None


class HostConsumer(BaseGameConsumer):
    group_builder = staticmethod(host_group)

    @database_sync_to_async
    def _authenticate(self, token):
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        try:
            host_token = HostToken.objects.select_related("user").get(
                token_hash=token_hash
            )
        except HostToken.DoesNotExist:
            return False

        if host_token.expires_at <= timezone.now():
            host_token.delete()
            return False
        if not host_token.user.is_active:
            return False

        try:
            game = Game.objects.get(code=self.game_code)
        except Game.DoesNotExist:
            return False

        self.host_user_id = host_token.user_id
        return game.host_id == self.host_user_id

    async def authenticate(self, token):
        return await self._authenticate(token)

    @database_sync_to_async
    def _snapshot(self):
        game = Game.objects.select_related("question_set").get(
            code=self.game_code
        )
        return host_game_state(game)

    async def snapshot(self):
        return await self._snapshot()


class GuestConsumer(BaseGameConsumer):
    group_builder = staticmethod(guest_group)

    @database_sync_to_async
    def _authenticate(self, token):
        try:
            game = Game.objects.get(code=self.game_code)
            participant = participant_for_token(game, token)
        except (Game.DoesNotExist, GameParticipant.DoesNotExist):
            return False
        self.participant_id = participant.id
        return True

    async def authenticate(self, token):
        authenticated = await self._authenticate(token)
        if authenticated:
            await self.touch()
        return authenticated

    @database_sync_to_async
    def _touch(self):
        participant = GameParticipant.objects.get(pk=self.participant_id)
        participant.last_seen_at = timezone.now()
        participant.save(update_fields=["last_seen_at"])

    async def touch(self):
        await self._touch()

    @database_sync_to_async
    def _participant_left_payload(self):
        try:
            participant = GameParticipant.objects.get(
                pk=self.participant_id
            )
        except GameParticipant.DoesNotExist:
            return None
        if participant.abandoned_at is not None:
            return None
        if participant.last_seen_at > timezone.now() - timedelta(seconds=10):
            return None
        return {
            "participant_id": participant.id,
            "participant_count": participant.game.participants.filter(
                abandoned_at__isnull=True
            ).count(),
        }

    async def participant_left_payload(self):
        return await self._participant_left_payload()

    @database_sync_to_async
    def _snapshot(self):
        game = Game.objects.select_related("question_set").get(
            code=self.game_code
        )
        participant = GameParticipant.objects.get(pk=self.participant_id)
        return guest_snapshot(game, participant)

    async def snapshot(self):
        return await self._snapshot()
