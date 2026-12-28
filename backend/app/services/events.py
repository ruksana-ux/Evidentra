import asyncio
import json
from typing import Any, AsyncIterator

import redis.asyncio as aioredis

from app.core.config import settings

SSE_PREFIX = "evidentra:sse:"
TERMINAL_STATUSES = {"completed", "failed", "cancelled"}


def stream_key(job_id: str) -> str:
    """Return the namespaced Redis Stream key for a research job."""
    return f"{SSE_PREFIX}{job_id}"


class EventBroker:
    """Durable Redis Streams SSE broker with automatic in-memory fallback."""

    def __init__(self) -> None:
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._queues: dict[str, asyncio.Queue] = {}
        self._redis: aioredis.Redis | None = None

    def _use_redis(self) -> bool:
        return bool((settings.redis_url or "").strip())

    def _get_redis(self) -> aioredis.Redis:
        if self._redis is None:
            self._redis = aioredis.from_url(settings.redis_url, decode_responses=True)
        return self._redis

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None

    def init_job(self, job_id: str) -> None:
        self._events[job_id] = []
        self._queues[job_id] = asyncio.Queue()

    def clear(self) -> None:
        self._events.clear()
        self._queues.clear()

    def delete_job(self, job_id: str) -> None:
        self._events.pop(job_id, None)
        self._queues.pop(job_id, None)

    async def publish(self, job_id: str, event: dict[str, Any]) -> None:
        self._events.setdefault(job_id, []).append(event)
        q = self._queues.get(job_id)
        if q is not None:
            q.put_nowait(event)
        if self._use_redis():
            client = self._get_redis()
            await client.xadd(stream_key(job_id), {"data": json.dumps(event)})

    async def history(self, job_id: str) -> list[dict[str, Any]]:
        if self._use_redis():
            client = self._get_redis()
            entries = await client.xrange(stream_key(job_id), min="-", max="+")
            return [json.loads(fields["data"]) for _, fields in entries if "data" in fields]
        return list(self._events.get(job_id, []))

    async def stream(self, job_id: str, status_fn) -> AsyncIterator[str]:
        if self._use_redis():
            client = self._get_redis()
            key = stream_key(job_id)
            last_id = "0-0"
            entries = await client.xrange(key, min="-", max="+")
            for entry_id, fields in entries:
                last_id = entry_id
                if "data" in fields:
                    yield f"data: {fields['data']}\n\n"
            while status_fn(job_id) not in TERMINAL_STATUSES:
                resp = await client.xread({key: last_id}, block=15000, count=20)
                if not resp:
                    yield ": keep-alive\n\n"
                    continue
                for _, stream_entries in resp:
                    for entry_id, fields in stream_entries:
                        last_id = entry_id
                        if "data" in fields:
                            yield f"data: {fields['data']}\n\n"
            yield "event: done\ndata: {}\n\n"
            return

        for item in self._events.get(job_id, []):
            yield f"data: {json.dumps(item)}\n\n"
        q = self._queues.setdefault(job_id, asyncio.Queue())
        while status_fn(job_id) not in TERMINAL_STATUSES:
            try:
                item = await asyncio.wait_for(q.get(), timeout=15)
                yield f"data: {json.dumps(item)}\n\n"
            except asyncio.TimeoutError:
                yield ": keep-alive\n\n"
        yield "event: done\ndata: {}\n\n"


event_broker = EventBroker()
