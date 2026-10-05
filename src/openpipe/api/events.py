"""Server-sent events: per run and global."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from openpipe.api.deps import Svc
from openpipe.api.runs import get_run
from openpipe.models import FINAL_RUN_STATUSES


logger = logging.getLogger(__name__)
router = APIRouter(tags=["events"])

HEARTBEAT_SECONDS = 15.0
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def sse(kind: str, data: object) -> str:
    """Format one server-sent event."""
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _run_stream(svc: Svc, run_id: str, after: int) -> AsyncIterator[str]:
    subscription = svc.run_manager.subscribe(run_id)
    try:
        run = get_run(svc, run_id)
        yield sse("run", run.model_dump())
        last = after
        for line in svc.logs.read(run_id, after=after):
            last = line.seq
            yield sse("log", line.model_dump())
        if run.status in FINAL_RUN_STATUSES and not svc.run_manager.is_active(run_id):
            yield sse("end", {"status": run.status})
            return
        while True:
            try:
                event = await asyncio.wait_for(subscription.queue.get(), HEARTBEAT_SECONDS)
            except TimeoutError:
                yield ": ping\n\n"
                continue
            if event.kind == "log":
                if event.data["seq"] <= last:
                    continue
                last = event.data["seq"]
            yield sse(event.kind, event.data)
            if event.kind == "end":
                return
    finally:
        subscription.close()


async def _global_stream(svc: Svc) -> AsyncIterator[str]:
    subscription = svc.run_manager.subscribe(None)
    try:
        yield ": connected\n\n"
        while True:
            try:
                event = await asyncio.wait_for(subscription.queue.get(), HEARTBEAT_SECONDS)
            except TimeoutError:
                yield ": ping\n\n"
                continue
            yield sse("run", event.data)
    finally:
        subscription.close()


@router.get("/runs/{run_id}/events")
async def run_events(run_id: str, svc: Svc, after: int = 0) -> StreamingResponse:
    """Stream ``run``, ``log`` and ``end`` events of one run (history is replayed from ``after``)."""
    get_run(svc, run_id)
    return StreamingResponse(_run_stream(svc, run_id, after), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/events")
async def all_events(svc: Svc) -> StreamingResponse:
    """Stream a ``run`` event for every run change (dashboard live updates)."""
    return StreamingResponse(_global_stream(svc), media_type="text/event-stream", headers=SSE_HEADERS)
