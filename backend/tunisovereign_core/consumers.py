
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import Municipality
from .realtime import ALLOWED_EVENTS


@database_sync_to_async
def can_access_municipality(header, municipality_id):

    try:
        auth = JWTAuthentication()

        raw_token = auth.get_raw_token(header)

        if raw_token is None:
            return False

        token = auth.get_validated_token(raw_token)
        user = auth.get_user(token)

    except AuthenticationFailed:
        return False

    if not user.is_active:
        return False

    municipalities = Municipality.objects.filter(
        id=municipality_id
    )

    if user.is_superuser or user.role == "NATIONAL_ADMIN":
        return municipalities.exists()

    if user.role == "REGIONAL_AUDITOR":
        return municipalities.filter(
            governorate__name__iexact=user.governorate
        ).exists()

    if user.role in ("COOP_MEMBER", "AGENT_SERVICE"):
        return municipalities.filter(
            id=user.municipality_id
        ).exists()

    return False


class DashboardConsumer(AsyncJsonWebsocketConsumer):

    async def connect(self):

        self.municipality_id = self.scope[
            "url_route"
        ]["kwargs"]["municipality_id"]

        headers = dict(self.scope["headers"])

        self.auth_header = headers.get(
            b"authorization", b""
        )

        allowed = await can_access_municipality(
            self.auth_header,
            self.municipality_id,
        )

        if not allowed:
            await self.close(code=4403)
            return

        self.group_name = (
            f"municipality.{self.municipality_id}"
        )

        await self.channel_layer.group_add(
            self.group_name,
            self.channel_name,
        )

        await self.accept()

        await self.send_json({
            "event": "connected",
            "municipality_id": self.municipality_id,
        })

    async def disconnect(self, close_code):

        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(
                self.group_name,
                self.channel_name,
            )

    async def receive_json(self, content, **kwargs):

        await self.close(code=4400)

    async def dashboard_event(self, event):

        allowed = await can_access_municipality(
            self.auth_header,
            self.municipality_id,
        )

        if not allowed:
            await self.close(code=4403)
            return

        payload = event["payload"]

        if (
            payload.get("event") in ALLOWED_EVENTS
            and payload.get("municipality_id")
            == self.municipality_id
        ):
            await self.send_json({
                "event": payload["event"],
                "municipality_id": self.municipality_id,
                "timestamp": payload["timestamp"],
            })
