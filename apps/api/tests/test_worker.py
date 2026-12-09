from lecture_assistant.entrypoints.worker import WorkerSettings, ping


async def test_ping_job_returns_pong() -> None:
    assert await ping({}) == "pong"


def test_worker_registers_jobs_and_redis() -> None:
    assert ping in WorkerSettings.functions
    assert WorkerSettings.redis_settings.host


def test_worker_polls_processing_jobs() -> None:
    from lecture_assistant.entrypoints.worker import _poll_cron, run_processing_jobs  # noqa: PLC0415
    from tests.conftest import make_settings  # noqa: PLC0415

    assert run_processing_jobs in WorkerSettings.functions
    every_ten = _poll_cron(make_settings(jobs_poll_seconds=10))
    assert every_ten.second == {0, 10, 20, 30, 40, 50}
    assert every_ten.timeout_s == 10800  # long enough for a two-hour lecture
    every_two_minutes = _poll_cron(make_settings(jobs_poll_seconds=120))
    assert every_two_minutes.minute == set(range(0, 60, 2))
