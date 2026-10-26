"""``/api/settings/aws-login``: device-code AWS SSO login triggered from the Settings page."""

import asyncio
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from openpipe.api.deps import Svc
from openpipe.api.events import SSE_HEADERS, sse
from openpipe.aws_login import AwsLoginSession


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/settings/aws-login", tags=["aws-login"])

HEARTBEAT_SECONDS = 15.0


class AwsLoginRequest(BaseModel):
    """Body of ``POST /api/settings/aws-login/start``."""

    profile: str = ""


class AwsLoginStatus(BaseModel):
    """Current state of the host's device-code AWS login."""

    state: str
    profile: str
    url: str | None = None
    code: str | None = None


def _status_of(session: AwsLoginSession) -> AwsLoginStatus:
    code = session.device_code
    return AwsLoginStatus(
        state=session.state,
        profile=session.profile,
        url=code["url"] if code else None,
        code=code["code"] if code else None,
    )


@router.get("")
async def aws_login_status(svc: Svc) -> AwsLoginStatus:
    """Return the current state of the host's device-code login, so the UI can reattach to one in flight."""
    return _status_of(svc.aws_login)


@router.post("/start")
async def start_aws_login(body: AwsLoginRequest, svc: Svc) -> AwsLoginStatus:
    """Start ``aws sso login --use-device-code`` on the host (409 when one is already running)."""
    svc.aws_login.start(body.profile or None)
    return _status_of(svc.aws_login)


@router.post("/cancel")
async def cancel_aws_login(svc: Svc) -> AwsLoginStatus:
    """Cancel the in-flight login, if any (no-op otherwise)."""
    await svc.aws_login.cancel()
    return _status_of(svc.aws_login)


async def _aws_login_stream(svc: Svc) -> AsyncIterator[str]:
    session = svc.aws_login
    queue = session.queue
    if queue is None:
        yield ": no login has been started yet\n\n"
        return
    if session.device_code:
        # A login already running (or just finished) when this connection opens: the device-code event was likely
        # already pulled off the shared queue by an earlier, now-closed connection (e.g. the dialog was closed and
        # reopened while waiting for approval) — asyncio.Queue has no replay, so without this a reattached client
        # would be stuck on "waiting for the device code" forever even though it was already shown once.
        yield sse("device_code", session.device_code)
    while True:
        try:
            event = await asyncio.wait_for(queue.get(), HEARTBEAT_SECONDS)
        except TimeoutError:
            yield ": ping\n\n"
            continue
        yield sse(str(event["kind"]), event["data"])
        if event["kind"] == "done":
            return


@router.get("/events")
async def aws_login_events(svc: Svc) -> StreamingResponse:
    """Stream ``log``, ``device_code`` and ``done`` events of the current (or most recent) login."""
    return StreamingResponse(_aws_login_stream(svc), media_type="text/event-stream", headers=SSE_HEADERS)
