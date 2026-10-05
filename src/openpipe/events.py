"""In-process pub/sub used for the SSE endpoints (per run and global)."""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Literal


logger = logging.getLogger(__name__)

EventKind = Literal["log", "run", "end"]


@dataclass(frozen=True)
class BusEvent:
    """One event: ``log`` carries a LogLine, ``run`` a Run snapshot, ``end`` closes a run stream."""

    kind: EventKind
    run_id: str
    data: dict[str, Any]


class Subscription:
    """A queue receiving events of one run (or of every run when ``run_id`` is ``None``)."""

    def __init__(self, bus: "EventBus", run_id: str | None) -> None:
        """Register on ``bus``."""
        self.run_id = run_id
        self.queue: asyncio.Queue[BusEvent] = asyncio.Queue()
        self._bus = bus

    def close(self) -> None:
        """Unsubscribe."""
        self._bus.unsubscribe(self)


class EventBus:
    """Fan-out of :class:`BusEvent` to subscribers; never blocks the publisher."""

    def __init__(self) -> None:
        """Create an empty bus."""
        self._subscriptions: set[Subscription] = set()

    def subscribe(self, run_id: str | None = None) -> Subscription:
        """Subscribe to one run (all kinds) or, with ``None``, to ``run`` events of every run."""
        subscription = Subscription(self, run_id)
        self._subscriptions.add(subscription)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        """Remove ``subscription`` (idempotent)."""
        self._subscriptions.discard(subscription)

    def publish(self, event: BusEvent) -> None:
        """Deliver ``event`` to every interested subscriber."""
        for subscription in list(self._subscriptions):
            if subscription.run_id == event.run_id or (subscription.run_id is None and event.kind == "run"):
                subscription.queue.put_nowait(event)

    @property
    def subscriber_count(self) -> int:
        """Number of active subscriptions."""
        return len(self._subscriptions)
