import asyncio
import json
import time
from typing import Any, AsyncIterator

import redis.asyncio as aioredis

from app.core.config import settings

SSE_PREFIX = "evidentra:sse:"
TERMINAL_STATUSES = {"completed", "failed", "cancelled"}
# Every Redis operation is bounded so a degraded Upstash connection can never
# stall job completion or SSE delivery; the in-memory broker remains primary.
REDIS_OP_TIMEOUT_SECONDS = 1.0
REDIS_RETRY_COOLDOWN_SECONDS = 3.0


def stream_key(job_id: str) -> str:
    """Return the namespaced Redis Stream key for a research job."""
    return f"{SSE_PREFIX}{job_id}"


class EventBroker:
    """Durable Redis Streams SSE broker with automatic in-memory fallback."""

    def __init__(self) -> None:
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._queues: dict[str, asyncio.Queue] = {}
        self._redis: aioredis.Redis | None = None
        self._redis_retry_after: float = 0.0

    def _use_redis(self) -> bool:
        return bool((settings.redis_url or "").strip())

    def _get_redis(self) -> aioredis.Redis:
        if self._redis is None:
            self._redis = aioredis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=REDIS_OP_TIMEOUT_SECONDS,
                socket_timeout=REDIS_OP_TIMEOUT_SECONDS,
            )
        return self._redis

    async def close(self) -> None:
        if self._redis is not None:
            try:
                await asyncio.wait_for(
                    self._redis.aclose(), timeout=REDIS_OP_TIMEOUT_SECONDS
                )
            except Exception:
                pass
            self._redis = None
        self._redis_retry_after = 0.0

    def init_job(self, job_id: str) -> None:
        self._events[job_id] = []
        self._queues[job_id] = asyncio.Queue()

    def clear(self) -> None:
        self._events.clear()
        self._queues.clear()
        self._redis_retry_after = 0.0

    def delete_job(self, job_id: str) -> None:
        self._events.pop(job_id, None)
        self._queues.pop(job_id, None)

    async def publish(self, job_id: str, event: dict[str, Any]) -> None:
        # Always deliver to the in-memory broker first; Redis is durable
        # mirroring and must never block or fail job completion.
        self._events.setdefault(job_id, []).append(event)
        q = self._queues.get(job_id)
        if q is not None:
            q.put_nowait(event)
        if not self._use_redis():
            return
        force_attempt = str(event.get("status") or "") in TERMINAL_STATUSES
        if not force_attempt and time.monotonic() < self._redis_retry_after:
            return
        try:
            client = self._get_redis()
            await asyncio.wait_for(
                client.xadd(stream_key(job_id), {"data": json.dumps(event)}),
                timeout=REDIS_OP_TIMEOUT_SECONDS,
            )
            self._redis_retry_after = 0.0
        except Exception:
            self._redis_retry_after = time.monotonic() + REDIS_RETRY_COOLDOWN_SECONDS

    async def history(self, job_id: str) -> list[dict[str, Any]]:
        if self._use_redis():
            try:
                client = self._get_redis()
                entries = await asyncio.wait_for(
                    client.xrange(stream_key(job_id), min="-", max="+"),
                    timeout=REDIS_OP_TIMEOUT_SECONDS,
                )
                return [
                    json.loads(fields["data"])
                    for _, fields in entries
                    if "data" in fields
                ]
            except Exception:
                self._redis_retry_after = time.monotonic() + REDIS_RETRY_COOLDOWN_SECONDS
        return list(self._events.get(job_id, []))

    async def _stream_redis(self, job_id: str, status_fn) -> AsyncIterator[str]:
        client = self._get_redis()
        key = stream_key(job_id)
        last_id = "0-0"
        entries = await asyncio.wait_for(
            client.xrange(key, min="-", max="+"),
            timeout=REDIS_OP_TIMEOUT_SECONDS,
        )
        for entry_id, fields in entries:
            last_id = entry_id
            if "data" in fields:
                yield f"data: {fields['data']}\n\n"
        while status_fn(job_id) not in TERMINAL_STATUSES:
            resp = await asyncio.wait_for(
                client.xread({key: last_id}, block=2000, count=20),
                timeout=REDIS_OP_TIMEOUT_SECONDS + 2.0,
            )
            if not resp:
                yield ": keep-alive\n\n"
                continue
            for _, stream_entries in resp:
                for entry_id, fields in stream_entries:
                    last_id = entry_id
                    if "data" in fields:
                        yield f"data: {fields['data']}\n\n"
        yield "event: done\ndata: {}\n\n"

    async def _stream_memory(self, job_id: str, status_fn) -> AsyncIterator[str]:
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

    async def stream(self, job_id: str, status_fn) -> AsyncIterator[str]:
        if self._use_redis():
            try:
                async for chunk in self._stream_redis(job_id, status_fn):
                    yield chunk
                return
            except Exception:
                self._redis_retry_after = time.monotonic() + REDIS_RETRY_COOLDOWN_SECONDS
        async for chunk in self._stream_memory(job_id, status_fn):
            yield chunk


event_broker = EventBroker()
