"""Exercise real concurrent live viewers without logging lecture text or credentials.

Usage: LIVE_LOAD_TOKEN=... uv run python scripts/load_live.py --lecture-id UUID
Start recording once the JSON readiness line appears. The default is 300 viewers.
"""

import argparse
import asyncio
import contextlib
import json
import math
import os
import sys
import time
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass
class Measurement:
    ready: bool = False
    failed: bool = False
    failure: str | None = None
    finals: set[int] = field(default_factory=set)
    duplicates: int = 0
    latencies_ms: list[float] = field(default_factory=list)


async def events(response: httpx.Response) -> AsyncIterator[tuple[str, str, str]]:
    """Decode SSE boundaries, including multiline data and comments."""
    name, cursor = "message", ""
    data: list[str] = []
    async for line in response.aiter_lines():
        if not line:
            if data:
                yield name, cursor, "\n".join(data)
            name, cursor, data = "message", "", []
            continue
        if line.startswith(":"):
            continue
        key, separator, value = line.partition(":")
        if not separator:
            value = ""
        elif value.startswith(" "):
            value = value[1:]
        if key == "event":
            name = value
        elif key == "id":
            cursor = value
        elif key == "data":
            data.append(value)


def percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(len(ordered) * quantile) - 1)
    return round(ordered[index], 2)


def summarize(measurements: list[Measurement]) -> dict[str, Any]:
    latencies = [value for item in measurements for value in item.latencies_ms]
    counts = [len(item.finals) for item in measurements]
    return {
        "clients": len(measurements),
        "connected": sum(item.ready for item in measurements),
        "failed": sum(item.failed for item in measurements),
        "failure_counts": dict(Counter(item.failure for item in measurements if item.failure)),
        "finals_per_viewer_min": min(counts),
        "finals_per_viewer_max": max(counts),
        "duplicate_final_deliveries": sum(item.duplicates for item in measurements),
        "delivery_latency_ms_p50": percentile(latencies, 0.5),
        "delivery_latency_ms_p95": percentile(latencies, 0.95),
        "delivery_latency_samples": len(latencies),
    }


async def watch(
    *,
    item: Measurement,
    client: httpx.AsyncClient,
    url: str,
    token: str,
    startup: asyncio.Semaphore,
    update_ready: Callable[[], None],
    stopping: asyncio.Event,
) -> None:
    # Ramp connection setup to avoid measuring the host's TCP accept-backlog limit.
    # Every reader remains open after setup; measurement starts only when all exist.
    await startup.acquire()
    starting = True
    ended = False
    try:
        async with client.stream(
            "GET", url, headers={"Authorization": f"Bearer {token}", "Accept": "text/event-stream"}
        ) as response:
            response.raise_for_status()
            async for name, cursor, raw in events(response):
                payload = json.loads(raw)
                if name == "snapshot":
                    item.ready = True
                    if starting:
                        starting = False
                        startup.release()
                    update_ready()
                elif name == "segment.final":
                    seq = int(payload["seq"])
                    if seq in item.finals:
                        item.duplicates += 1
                    item.finals.add(seq)
                    if cursor and cursor.split("-", maxsplit=1)[0].isdigit():
                        published_ms = int(cursor.split("-", maxsplit=1)[0])
                        item.latencies_ms.append(max(0, time.time() * 1000 - published_ms))
                elif name == "status" and payload.get("status") == "ended":
                    ended = True
        if not stopping.is_set() and not ended:
            item.failed = True
            item.failure = "stream-ended"
    except httpx.HTTPStatusError as failure:
        item.failed = True
        item.failure = f"http-{failure.response.status_code}"
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as failure:
        item.failed = True
        item.failure = type(failure).__name__
    finally:
        if starting:
            startup.release()
        update_ready()


async def run_load(
    *,
    base_url: str,
    lecture_id: uuid.UUID,
    token: str,
    clients: int,
    seconds: float,
    ready_timeout: float,
    on_ready: Callable[[], Coroutine[Any, Any, None]] | None = None,
) -> dict[str, Any]:
    measurements = [Measurement() for _ in range(clients)]
    ready = asyncio.Event()
    stopping = asyncio.Event()
    startup = asyncio.Semaphore(min(25, clients))

    def update_ready() -> None:
        if all(item.ready or item.failed for item in measurements):
            ready.set()

    limits = httpx.Limits(max_connections=clients, max_keepalive_connections=clients)
    timeout = httpx.Timeout(connect=ready_timeout, read=None, write=10, pool=ready_timeout)
    async with httpx.AsyncClient(limits=limits, timeout=timeout) as client:
        tasks = [
            asyncio.create_task(
                watch(
                    item=item,
                    client=client,
                    url=f"{base_url.rstrip('/')}/api/v1/lectures/{lecture_id}/live",
                    token=token,
                    startup=startup,
                    update_ready=update_ready,
                    stopping=stopping,
                )
            )
            for item in measurements
        ]
        try:
            async with asyncio.timeout(ready_timeout):
                await ready.wait()
            if all(item.ready and not item.failed for item in measurements):
                sys.stdout.write(
                    json.dumps({"ready_viewers": clients, "measurement_seconds": seconds}) + "\n"
                )
                sys.stdout.flush()
                async with asyncio.TaskGroup() as work:
                    work.create_task(asyncio.sleep(seconds))
                    if on_ready is not None:
                        work.create_task(on_ready())
        finally:
            stopping.set()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    return summarize(measurements)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--lecture-id", type=uuid.UUID, required=True)
    parser.add_argument("--clients", type=int, default=300)
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--ready-timeout", type=float, default=60)
    parser.add_argument("--min-final-events", type=int, default=1)
    args = parser.parse_args()
    token = os.environ.get("LIVE_LOAD_TOKEN", "")
    if not token:
        parser.error("set LIVE_LOAD_TOKEN to an enrolled student's or course staff's access token")
    if (
        args.clients < 1
        or args.seconds <= 0
        or args.ready_timeout <= 0
        or args.min_final_events < 0
    ):
        parser.error("clients/timeouts must be positive and min-final-events nonnegative")
    try:
        summary = asyncio.run(
            run_load(
                base_url=args.base_url,
                lecture_id=args.lecture_id,
                token=token,
                clients=args.clients,
                seconds=args.seconds,
                ready_timeout=args.ready_timeout,
            )
        )
    except (TimeoutError, RuntimeError):
        sys.stderr.write("Live load run failed to establish all viewers within the deadline.\n")
        return 1
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    return int(
        summary["connected"] < args.clients
        or summary["failed"] > 0
        or summary["finals_per_viewer_min"] < args.min_final_events
    )


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        raise SystemExit(main())
