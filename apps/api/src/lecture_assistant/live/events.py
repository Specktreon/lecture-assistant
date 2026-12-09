"""Bounded per-lecture Redis event logs; Postgres remains the durable transcript.

Consumers keep a Redis cursor, never a per-viewer queue. The memory implementation
has deterministic IDs and the same replay/trim/blocking semantics for tests.
"""

import asyncio
import json
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

from redis.asyncio import Redis
from redis.exceptions import RedisError, ResponseError

_CURSOR = re.compile(r"[0-9]{1,20}-[0-9]{1,20}\Z")
_MAX_ID_PART = 2**64 - 1


def valid_cursor(value: str) -> bool:
    return bool(_CURSOR.fullmatch(value)) and all(
        int(part) <= _MAX_ID_PART for part in value.split("-")
    )


def _order(value: str) -> tuple[int, int]:
    first, second = value.split("-")
    return int(first), int(second)


@dataclass(frozen=True)
class StreamEvent:
    id: str
    event: str
    data: dict[str, Any]


@dataclass(frozen=True)
class StreamBounds:
    first_id: str | None
    last_id: str | None

    @property
    def cursor(self) -> str:
        return self.last_id or "0-0"


def cursor_in_bounds(cursor: str, bounds: StreamBounds) -> bool:
    if not valid_cursor(cursor):
        return False
    if bounds.first_id is None or bounds.last_id is None:
        return cursor == "0-0"
    return _order(bounds.first_id) <= _order(cursor) <= _order(bounds.last_id)


class EventBrokerUnavailable(Exception):  # noqa: N818 - shared transport contract
    """The transient event log is unavailable; recover durable state from Postgres."""


class EventBroker(Protocol):
    async def append(self, lecture_id: uuid.UUID, event: str, data: dict[str, Any]) -> str: ...

    async def bounds(self, lecture_id: uuid.UUID) -> StreamBounds: ...

    async def read(
        self, lecture_id: uuid.UUID, after_id: str, *, block_ms: int = 1000, count: int = 100
    ) -> list[StreamEvent]: ...

    async def source_status(self, lecture_id: uuid.UUID) -> dict[str, Any] | None: ...

    async def want_language(self, lecture_id: uuid.UUID, language: str, ttl_seconds: int) -> None:
        """A viewer reads `language`: keep it wanted for `ttl_seconds` (ADR 0025)."""
        ...

    async def wanted_languages(self, lecture_id: uuid.UUID) -> set[str]:
        """Languages some viewer refreshed recently. Live translation follows these."""
        ...


# One operation keeps stream retention and the source projection consistent. A
# draining old recording must not replace its successor's live source status.
_APPEND = """
local id = redis.call('XADD', KEYS[1], 'MAXLEN', ARGV[3], '*', 'event', ARGV[1], 'data', ARGV[2])
redis.call('EXPIRE', KEYS[1], ARGV[4])
if ARGV[1] == 'status' then
    local incoming = cjson.decode(ARGV[2])
    local previous = redis.call('GET', KEYS[2])
    local replace = not previous
    if previous then
        local old = cjson.decode(previous)
        replace = incoming.session_id == old.session_id or
            (incoming.session_started_us or 0) > (old.session_started_us or 0)
    end
    if replace then redis.call('SET', KEYS[2], ARGV[2]) end
end
redis.call('EXPIRE', KEYS[2], ARGV[4])
return id
"""


def _string(value: Any) -> str:
    return value.decode("utf-8") if isinstance(value, bytes) else str(value)


_WANT = """
redis.call('ZADD', KEYS[1], ARGV[1], ARGV[2])
redis.call('EXPIRE', KEYS[1], ARGV[3])
return 1
"""


class RedisEventBroker:
    def __init__(
        self, redis: Redis, *, maxlen: int = 20_000, ttl_seconds: int = 86_400, prefix: str = "live"
    ) -> None:
        self._redis = redis
        self._maxlen = maxlen
        self._ttl_seconds = ttl_seconds
        self._prefix = prefix

    def _key(self, lecture_id: uuid.UUID) -> str:
        return f"{self._prefix}:{lecture_id}"

    async def append(self, lecture_id: uuid.UUID, event: str, data: dict[str, Any]) -> str:
        key = self._key(lecture_id)
        try:
            result = await cast(
                Awaitable[Any],
                self._redis.eval(
                    _APPEND,
                    2,
                    key,
                    f"{key}:source",
                    event,
                    json.dumps(data, ensure_ascii=False),
                    str(self._maxlen),
                    str(self._ttl_seconds),
                ),
            )
            return _string(result)
        except (RedisError, OSError, TimeoutError):
            raise EventBrokerUnavailable("Live event log unavailable") from None

    async def bounds(self, lecture_id: uuid.UUID) -> StreamBounds:
        try:
            info = await self._redis.xinfo_stream(self._key(lecture_id))
            first, last = info["first-entry"], info["last-entry"]
            return StreamBounds(
                _string(first[0]) if first else None, _string(last[0]) if last else None
            )
        except ResponseError as exc:
            if "no such key" in str(exc).lower():
                return StreamBounds(None, None)
            raise EventBrokerUnavailable("Live event log unavailable") from None
        except (RedisError, OSError, TimeoutError):
            raise EventBrokerUnavailable("Live event log unavailable") from None

    async def read(
        self, lecture_id: uuid.UUID, after_id: str, *, block_ms: int = 1000, count: int = 100
    ) -> list[StreamEvent]:
        if not valid_cursor(after_id):
            raise ValueError("Invalid live event cursor")
        try:
            batches = await self._redis.xread(
                {self._key(lecture_id): after_id},
                count=count,
                block=block_ms if block_ms > 0 else None,
            )
            events = []
            for _key, entries in batches:
                for event_id, fields in entries:
                    decoded = {_string(key): value for key, value in fields.items()}
                    events.append(
                        StreamEvent(
                            _string(event_id),
                            _string(decoded["event"]),
                            json.loads(decoded["data"]),
                        )
                    )
        except (RedisError, OSError, TimeoutError, ValueError, KeyError):
            raise EventBrokerUnavailable("Live event log unavailable") from None
        else:
            return events

    async def source_status(self, lecture_id: uuid.UUID) -> dict[str, Any] | None:
        try:
            value = await self._redis.get(f"{self._key(lecture_id)}:source")
            if value is None:
                return None
            data: dict[str, Any] = json.loads(value)
        except (RedisError, OSError, TimeoutError, ValueError):
            raise EventBrokerUnavailable("Live event log unavailable") from None
        else:
            return data

    async def want_language(self, lecture_id: uuid.UUID, language: str, ttl_seconds: int) -> None:
        try:
            await cast(
                Awaitable[Any],
                self._redis.eval(
                    _WANT,
                    1,
                    f"{self._key(lecture_id)}:languages",
                    str(time.time() + ttl_seconds),
                    language,
                    str(max(ttl_seconds * 2, 60)),
                ),
            )
        except (RedisError, OSError, TimeoutError):
            raise EventBrokerUnavailable("Live event log unavailable") from None

    async def wanted_languages(self, lecture_id: uuid.UUID) -> set[str]:
        try:
            values = await self._redis.zrangebyscore(
                f"{self._key(lecture_id)}:languages", time.time(), "+inf"
            )
        except (RedisError, OSError, TimeoutError):
            raise EventBrokerUnavailable("Live event log unavailable") from None
        return {_string(value) for value in values}


@dataclass
class _MemoryStream:
    entries: list[StreamEvent] = field(default_factory=list)
    expires_at: float = 0
    source: dict[str, Any] | None = None


class MemoryEventBroker:
    def __init__(
        self,
        *,
        maxlen: int = 20_000,
        ttl_seconds: int = 86_400,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._maxlen = maxlen
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._streams: dict[uuid.UUID, _MemoryStream] = {}
        self._languages: dict[uuid.UUID, dict[str, float]] = {}
        self._next_id = 0
        self._condition = asyncio.Condition()

    def _stream(self, lecture_id: uuid.UUID) -> _MemoryStream:
        stream = self._streams.get(lecture_id)
        if stream is None or stream.expires_at <= self._clock():
            stream = _MemoryStream()
            self._streams[lecture_id] = stream
        return stream

    async def append(self, lecture_id: uuid.UUID, event: str, data: dict[str, Any]) -> str:
        async with self._condition:
            stream = self._stream(lecture_id)
            self._next_id += 1
            event_id = f"{self._next_id}-0"
            copied = json.loads(json.dumps(data))
            stream.entries.append(StreamEvent(event_id, event, copied))
            stream.entries = stream.entries[-self._maxlen :]
            stream.expires_at = self._clock() + self._ttl_seconds
            if event == "status" and (
                stream.source is None
                or copied.get("session_id") == stream.source.get("session_id")
                or copied.get("session_started_us", 0) > stream.source.get("session_started_us", 0)
            ):
                stream.source = copied
            self._condition.notify_all()
            return event_id

    async def bounds(self, lecture_id: uuid.UUID) -> StreamBounds:
        entries = self._stream(lecture_id).entries
        return StreamBounds(entries[0].id if entries else None, entries[-1].id if entries else None)

    async def read(
        self, lecture_id: uuid.UUID, after_id: str, *, block_ms: int = 1000, count: int = 100
    ) -> list[StreamEvent]:
        if not valid_cursor(after_id):
            raise ValueError("Invalid live event cursor")
        async with self._condition:
            deadline = asyncio.get_running_loop().time() + block_ms / 1000
            while True:
                entries = [
                    entry
                    for entry in self._stream(lecture_id).entries
                    if _order(entry.id) > _order(after_id)
                ][:count]
                if entries or block_ms <= 0:
                    return [
                        StreamEvent(item.id, item.event, json.loads(json.dumps(item.data)))
                        for item in entries
                    ]
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    return []
                try:
                    await asyncio.wait_for(self._condition.wait(), timeout=remaining)
                except TimeoutError:
                    return []

    async def source_status(self, lecture_id: uuid.UUID) -> dict[str, Any] | None:
        value = self._stream(lecture_id).source
        return json.loads(json.dumps(value)) if value is not None else None

    async def want_language(self, lecture_id: uuid.UUID, language: str, ttl_seconds: int) -> None:
        self._languages.setdefault(lecture_id, {})[language] = self._clock() + ttl_seconds

    async def wanted_languages(self, lecture_id: uuid.UUID) -> set[str]:
        now = self._clock()
        return {lang for lang, until in self._languages.get(lecture_id, {}).items() if until > now}
