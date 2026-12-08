"""Replay, retention and fan-out behave the same in memory and real Valkey."""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from redis.asyncio import Redis

from lecture_assistant.live.events import (
    EventBroker,
    EventBrokerUnavailable,
    MemoryEventBroker,
    RedisEventBroker,
    StreamBounds,
    StreamEvent,
    cursor_in_bounds,
    valid_cursor,
)


@pytest.fixture(params=["memory", "redis"])
async def broker(request: pytest.FixtureRequest) -> AsyncIterator[EventBroker]:
    if request.param == "memory":
        yield MemoryEventBroker(maxlen=50)
        return
    url = os.environ.get("TEST_REDIS_URL")
    if not url:
        pytest.skip("set TEST_REDIS_URL for the real Redis Streams adapter")
    redis = Redis.from_url(url, socket_connect_timeout=1)
    prefix = f"test-live:{uuid.uuid4()}"
    try:
        yield RedisEventBroker(redis, maxlen=50, prefix=prefix)
    finally:
        keys = [key async for key in redis.scan_iter(match=f"{prefix}:*")]
        if keys:
            await redis.delete(*keys)
        await redis.aclose()


async def test_order_replay_trim_and_course_isolation(broker: EventBroker) -> None:
    lecture_id, other = uuid.uuid4(), uuid.uuid4()
    assert await broker.bounds(lecture_id) == StreamBounds(None, None)
    ids = [await broker.append(lecture_id, "segment.final", {"seq": seq}) for seq in range(60)]
    await broker.append(other, "segment.final", {"seq": 999})

    bounds = await broker.bounds(lecture_id)
    assert bounds == StreamBounds(ids[10], ids[59])
    assert not cursor_in_bounds(ids[0], bounds)
    assert cursor_in_bounds(ids[10], bounds)
    assert not cursor_in_bounds("18446744073709551615-0", bounds)
    events = await broker.read(lecture_id, ids[55], block_ms=0)
    assert [event.id for event in events] == ids[56:]
    assert [event.data["seq"] for event in events] == [56, 57, 58, 59]
    assert await broker.read(lecture_id, ids[-1], block_ms=0) == []
    assert [event.data["seq"] for event in await broker.read(other, "0-0", block_ms=0)] == [999]


async def test_source_projection_rejects_late_old_session_status(broker: EventBroker) -> None:
    lecture_id = uuid.uuid4()
    old = {"session_id": "old", "session_started_us": 100, "status": "live"}
    newer = {"session_id": "new", "session_started_us": 200, "status": "live"}
    await broker.append(lecture_id, "status", old)
    await broker.append(lecture_id, "status", newer)
    await broker.append(lecture_id, "status", {**old, "status": "ended"})
    assert await broker.source_status(lecture_id) == newer
    reconnecting = {**newer, "status": "reconnecting_source"}
    await broker.append(lecture_id, "status", reconnecting)
    assert await broker.source_status(lecture_id) == reconnecting


async def test_blocking_read_wakes_and_timeout_is_finite(broker: EventBroker) -> None:
    lecture_id = uuid.uuid4()
    waiting = asyncio.create_task(broker.read(lecture_id, "0-0", block_ms=1000))
    await asyncio.sleep(0)
    assert not waiting.done()
    event_id = await broker.append(lecture_id, "status", {"session_id": "one", "status": "live"})
    assert [event.id for event in await asyncio.wait_for(waiting, 2)] == [event_id]
    assert await asyncio.wait_for(broker.read(lecture_id, event_id, block_ms=10), 1) == []


@pytest.mark.parametrize("lecture_count", [1, 10])
async def test_300_viewers_receive_every_final_across_isolated_lectures(
    broker: EventBroker,
    lecture_count: int,
) -> None:
    lectures = [uuid.uuid4() for _ in range(lecture_count)]

    async def watch(lecture_id: uuid.UUID) -> list[StreamEvent]:
        cursor = "0-0"
        received: list[StreamEvent] = []
        while len(received) < 10:
            batch = await broker.read(lecture_id, cursor, block_ms=1000)
            received.extend(batch)
            if batch:
                cursor = batch[-1].id
        return received

    viewers = [asyncio.create_task(watch(lectures[index % lecture_count])) for index in range(300)]
    try:
        for lecture_id in lectures:
            for seq in range(10):
                await broker.append(
                    lecture_id, "segment.final", {"seq": seq, "lecture": str(lecture_id)}
                )
        results = await asyncio.wait_for(asyncio.gather(*viewers), 15)
        for index, events in enumerate(results):
            assert [event.data["seq"] for event in events] == list(range(10))
            assert {event.data["lecture"] for event in events} == {
                str(lectures[index % lecture_count])
            }
    finally:
        for viewer in viewers:
            viewer.cancel()
        await asyncio.gather(*viewers, return_exceptions=True)


async def test_memory_expiration_and_payloads_are_isolated() -> None:
    now = [0.0]
    broker = MemoryEventBroker(ttl_seconds=10, clock=lambda: now[0])
    lecture_id = uuid.uuid4()
    original: dict[str, Any] = {"session_id": "one", "status": "live", "nested": [1]}
    await broker.append(lecture_id, "status", original)
    original["nested"].append(2)
    entries = await broker.read(lecture_id, "0-0", block_ms=0)
    assert entries[0].data["nested"] == [1]
    entries[0].data["nested"].append(3)
    source = await broker.source_status(lecture_id)
    assert source is not None
    assert source["nested"] == [1]
    now[0] = 11
    assert await broker.bounds(lecture_id) == StreamBounds(None, None)
    assert await broker.source_status(lecture_id) is None


@pytest.mark.parametrize("cursor", ["", "-1-0", "1", "1-0\n", "$", "a-b", "18446744073709551616-0"])
async def test_malformed_cursors_are_rejected(cursor: str) -> None:
    assert not valid_cursor(cursor)
    with pytest.raises(ValueError, match="Invalid live event cursor"):
        await MemoryEventBroker().read(uuid.uuid4(), cursor)


async def test_redis_adapter_normalizes_connection_errors() -> None:
    redis = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.01)
    broker = RedisEventBroker(redis)
    lecture_id = uuid.uuid4()
    try:
        with pytest.raises(EventBrokerUnavailable, match="Live event log unavailable"):
            await broker.append(lecture_id, "segment.final", {"text": "not logged"})
        with pytest.raises(EventBrokerUnavailable):
            await broker.bounds(lecture_id)
        with pytest.raises(EventBrokerUnavailable):
            await broker.read(lecture_id, "0-0", block_ms=0)
        with pytest.raises(EventBrokerUnavailable):
            await broker.source_status(lecture_id)
    finally:
        await redis.aclose()
