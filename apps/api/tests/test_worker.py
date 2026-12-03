from lecture_assistant.entrypoints.worker import WorkerSettings, ping


async def test_ping_job_returns_pong() -> None:
    assert await ping({}) == "pong"


def test_worker_registers_jobs_and_redis() -> None:
    assert ping in WorkerSettings.functions
    assert WorkerSettings.redis_settings.host
