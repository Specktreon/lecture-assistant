"""Study materials: generation, fact check, review, publication and study (Milestone I)."""

import json
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.ai.llm import FakeLLM, LLMError, OllamaLLM
from lecture_assistant.ai.replay import ReplayASR, ReplayBatchASR
from lecture_assistant.ai.translate import FakeTranslator
from lecture_assistant.audit.models import AuditLog
from lecture_assistant.jobs.models import JobKind, ProcessingJob
from lecture_assistant.jobs.runner import JobDeps, run_due
from lecture_assistant.live.ingest import IngestDeps
from lecture_assistant.live.storage import LocalAudioStore
from lecture_assistant.materials.generate import (
    NO_ANSWER,
    SOURCES_SUFFIX,
    Line,
    apply_verdicts,
    blocks_from,
    generate_materials,
    sections_from,
)
from lecture_assistant.materials.models import Flashcard, GenerationRun
from lecture_assistant.materials.schedule import CardState, schedule
from lecture_assistant.materials.schemas import Checked
from tests.conftest import MakeUser
from tests.courses_support import World
from tests.jobs_support import recorded_lecture
from tests.live_support import SCRIPT


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def ingest_deps(app: FastAPI, tmp_path: Path) -> IngestDeps:
    return IngestDeps(
        sessionmaker=app.state.sessionmaker,
        store=LocalAudioStore(tmp_path / "audio"),
        asr=ReplayASR(SCRIPT),
        spool_dir=tmp_path / "spool",
        drain_seconds=5,
        events=app.state.event_broker,
    )


@pytest.fixture
def job_deps(app: FastAPI, tmp_path: Path, llm: FakeLLM) -> JobDeps:
    return JobDeps(
        sessionmaker=app.state.sessionmaker,
        store=LocalAudioStore(tmp_path / "audio"),
        batch_asr=ReplayBatchASR(SCRIPT),
        stale_seconds=600,
        max_attempts=2,
        translator=FakeTranslator(),
        llm=llm,
    )


async def generated(
    client: httpx.AsyncClient, make_user: MakeUser, ingest_deps: IngestDeps, job_deps: JobDeps
) -> tuple[World, str]:
    """A recorded lecture whose final transcript, translations and materials ran."""
    w, lecture_id, _session = await recorded_lecture(client, make_user, ingest_deps)
    assert await run_due(job_deps) == 3
    return w, str(lecture_id)


def url(lecture_id: str, path: str = "materials") -> str:
    return f"/api/v1/lectures/{lecture_id}/{path}"


async def view(client: httpx.AsyncClient, lecture_id: str, headers: dict[str, str]) -> Any:
    response = await client.get(url(lecture_id), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def audit(db: AsyncSession, action: str) -> list[AuditLog]:
    return list(await db.scalars(select(AuditLog).where(AuditLog.action == action)))


# --- Generation ----------------------------------------------------------------------


async def test_final_transcript_drafts_cited_materials_for_the_teacher(
    *,
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    w, lecture_id = await generated(client, make_user, ingest_deps, job_deps)

    body = await view(client, lecture_id, w.teacher.headers)
    sections = body["notes"]["content"]["sections"]
    assert len(sections) == 5  # the fake makes one section per four lines
    assert sections[0]["title"] == "Part 1: Phrase numéro 1 du cours."
    blocks = [block for section in sections for block in section["blocks"]]
    assert [block["sources"] for block in blocks] == [[seq] for seq in range(20)]
    assert {block["verdict"] for block in blocks} == {"supported"}
    assert body["notes"]["author_type"] == "ai"
    assert len(body["summary"]["content"]["points"]) == 5
    assert len(body["cards"]) == 10
    assert {card["status"] for card in body["cards"]} == {"pending"}
    assert body["cards"][0]["sources"] == [0]
    assert (body["flagged"], body["pending_cards"]) == (0, 10)
    assert body["generation"]["status"] == "succeeded"
    assert (body["model"], body["published_at"], body["can_edit"]) == ("fake-llm", None, True)

    run = await db.scalar(select(GenerationRun))
    assert run is not None
    assert (run.status, run.model, run.prompt_version) == ("succeeded", "fake-llm", "m2")
    assert run.input_tokens > 0
    assert run.duration_ms is not None

    hidden = await client.get(url(lecture_id), headers=w.student.headers)
    assert hidden.status_code == 404
    assert hidden.json()["type"].endswith("materials-not-published")
    outsider = await client.get(url(lecture_id), headers=w.outsider.headers)
    assert outsider.status_code == 404


async def test_publication_shows_students_the_reviewed_version(
    *,
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    w, lecture_id = await generated(client, make_user, ingest_deps, job_deps)
    draft = await view(client, lecture_id, w.teacher.headers)
    first = draft["cards"][0]["id"]
    rejected = await client.patch(
        url(lecture_id, f"flashcards/{first}"),
        json={"status": "rejected"},
        headers=w.teacher.headers,
    )
    assert rejected.json()["status"] == "rejected"

    published = await client.post(url(lecture_id, "materials/publish"), headers=w.teacher.headers)
    assert published.status_code == 200, published.text
    assert published.json()["published_at"] is not None

    seen = await view(client, lecture_id, w.student.headers)
    assert seen["can_edit"] is False
    assert len(seen["notes"]["content"]["sections"]) == 5
    assert len(seen["cards"]) == 9  # the rejected card stays out
    assert {card["status"] for card in seen["cards"]} == {"approved"}

    # A later teacher edit is not visible until published again.
    notes = draft["notes"]
    sections = [
        {
            "id": s["id"],
            "title": s["title"],
            "blocks": [{"id": b["id"], "kind": b["kind"], "text": b["text"]} for b in s["blocks"]],
        }
        for s in notes["content"]["sections"]
    ]
    sections[0]["title"] = "Introduction"
    saved = await client.put(
        url(lecture_id, "materials/notes"),
        json={"base_version": notes["version"], "sections": sections},
        headers=w.teacher.headers,
    )
    assert saved.status_code == 200, saved.text
    seen = await view(client, lecture_id, w.student.headers)
    assert seen["notes"]["content"]["sections"][0]["title"] != "Introduction"

    assert len(await audit(db, "materials.published")) == 1
    assert len(await audit(db, "flashcard.updated")) == 1
    unpublished = await client.post(
        url(lecture_id, "materials/unpublish"), headers=w.teacher.headers
    )
    assert unpublished.json() == {"published_at": None}
    assert (await client.get(url(lecture_id), headers=w.student.headers)).status_code == 404


async def test_flagged_items_block_publication_until_the_teacher_decides(
    *,
    client: httpx.AsyncClient,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
    llm: FakeLLM,
) -> None:
    llm.unsupported_marker = "numéro 2 "  # the fact check doubts line 1
    w, lecture_id = await generated(client, make_user, ingest_deps, job_deps)
    draft = await view(client, lecture_id, w.teacher.headers)
    blocks = draft["notes"]["content"]["sections"][0]["blocks"]
    assert blocks[1]["verdict"] == "unsupported"
    assert blocks[1]["reason"] == "Not said in the cited lines."
    doubted = [card for card in draft["cards"] if card["verdict"] == "unsupported"]
    assert len(doubted) == 1
    # The block, its card, and the summary point drawn from it.
    assert draft["flagged"] == 3
    points = draft["summary"]["content"]["points"]
    assert [p["verdict"] for p in points].count("unsupported") == 1
    kept = await client.put(
        url(lecture_id, "materials/summary"),
        json={
            "base_version": draft["summary"]["version"],
            "points": [{"id": p["id"], "text": p["text"], "resolved": True} for p in points],
        },
        headers=w.teacher.headers,
    )
    assert kept.status_code == 200, kept.text
    assert all(p["resolved"] for p in kept.json()["content"]["points"])

    refused = await client.post(url(lecture_id, "materials/publish"), headers=w.teacher.headers)
    assert refused.status_code == 409
    assert refused.json()["type"].endswith("materials-flagged")

    sections = [
        {
            "id": s["id"],
            "title": s["title"],
            "blocks": [{"id": b["id"], "kind": b["kind"], "text": b["text"]} for b in s["blocks"]],
        }
        for s in draft["notes"]["content"]["sections"]
    ]
    sections[0]["blocks"][1]["text"] = "Phrase numéro 2, reformulée."
    sections[0]["blocks"].append({"kind": "example", "text": "Un exemple ajouté."})
    saved = await client.put(
        url(lecture_id, "materials/notes"),
        json={"base_version": draft["notes"]["version"], "sections": sections},
        headers=w.teacher.headers,
    )
    assert saved.status_code == 200, saved.text
    edited = saved.json()["content"]["sections"][0]["blocks"]
    assert edited[1]["resolved"] is True
    assert edited[1]["sources"] == [1]
    assert edited[-1]["id"].startswith("t")
    assert edited[-1]["sources"] == []
    assert saved.json()["author_type"] == "teacher"

    stale = await client.put(
        url(lecture_id, "materials/notes"),
        json={"base_version": draft["notes"]["version"], "sections": sections},
        headers=w.teacher.headers,
    )
    assert stale.status_code == 409
    assert stale.json()["type"].endswith("materials-changed")

    still = await client.post(url(lecture_id, "materials/publish"), headers=w.teacher.headers)
    assert still.status_code == 409  # the doubted card still waits
    await client.patch(
        url(lecture_id, f"flashcards/{doubted[0]['id']}"),
        json={"status": "approved"},
        headers=w.teacher.headers,
    )
    published = await client.post(url(lecture_id, "materials/publish"), headers=w.teacher.headers)
    assert published.status_code == 200, published.text


async def test_regeneration_keeps_teacher_work_unless_asked(
    *,
    app: FastAPI,
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
    llm: FakeLLM,
) -> None:
    w, lecture_id = await generated(client, make_user, ingest_deps, job_deps)
    draft = await view(client, lecture_id, w.teacher.headers)
    added = await client.post(
        url(lecture_id, "flashcards"),
        json={"question": "Question du professeur ?", "answer": "Réponse."},
        headers=w.teacher.headers,
    )
    assert added.status_code == 201
    assert (added.json()["status"], added.json()["ai_generated"]) == ("approved", False)

    # The automatic run (after a new final transcript) leaves it alone.
    calls = len(llm.calls)
    skipped = await generate_materials(
        app.state.sessionmaker, llm, uuid.UUID(lecture_id), force=False
    )
    assert skipped.skipped
    assert len(llm.calls) == calls

    requested = await client.post(
        url(lecture_id, "materials/regenerate"), headers=w.teacher.headers
    )
    assert requested.status_code == 202
    job = await db.scalar(
        select(ProcessingJob).where(
            ProcessingJob.kind == JobKind.GENERATE_MATERIALS.value,
            ProcessingJob.status == "pending",
        )
    )
    assert job is not None
    assert job.payload == {"force": True}
    assert await run_due(job_deps) == 1

    fresh = await view(client, lecture_id, w.teacher.headers)
    assert fresh["notes"]["version"] == draft["notes"]["version"] + 1
    assert len(fresh["cards"]) == 10  # the earlier cards are retired
    retired = await db.scalar(
        select(Flashcard).where(Flashcard.id == uuid.UUID(added.json()["id"]))
    )
    assert retired is not None
    assert retired.status == "retired"


async def test_regeneration_needs_a_finished_transcript(
    client: httpx.AsyncClient, make_user: MakeUser
) -> None:
    w = await World.build(client, make_user)
    lecture = await client.post(
        f"/api/v1/courses/{w.course_id}/lectures",
        json={
            "title": "Vide",
            "scheduled_start": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
            "source_language": "fr",
        },
        headers=w.teacher.headers,
    )
    lecture_id = lecture.json()["id"]
    response = await client.post(url(lecture_id, "materials/regenerate"), headers=w.teacher.headers)
    assert response.status_code == 409
    assert response.json()["type"].endswith("nothing-to-generate")
    empty = await view(client, lecture_id, w.teacher.headers)
    assert (empty["notes"], empty["cards"], empty["generation"]) == (None, [], None)
    nothing = await client.post(url(lecture_id, "materials/publish"), headers=w.teacher.headers)
    assert nothing.json()["type"].endswith("materials-empty")
    forbidden = await client.post(url(lecture_id, "materials/publish"), headers=w.student.headers)
    assert forbidden.status_code == 403


async def test_a_model_failure_marks_the_run_failed(
    *,
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
    llm: FakeLLM,
) -> None:
    llm.fail = True
    w, lecture_id = await generated(client, make_user, ingest_deps, job_deps)
    run = await db.scalar(select(GenerationRun))
    assert run is not None
    assert (run.status, run.error) == ("failed", "outline-failed")
    body = await view(client, lecture_id, w.teacher.headers)
    assert body["generation"]["status"] == "pending"  # retried later
    assert body["generation"]["error"] == "LLMError"


# --- Study ---------------------------------------------------------------------------


async def test_students_study_published_cards_on_a_schedule(
    *,
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    w, lecture_id = await generated(client, make_user, ingest_deps, job_deps)
    study = url(lecture_id, "flashcards/study")
    assert (await client.get(study, headers=w.student.headers)).status_code == 404
    await client.post(url(lecture_id, "materials/publish"), headers=w.teacher.headers)

    deck = (await client.get(study, headers=w.student.headers)).json()
    assert (len(deck["cards"]), deck["due"]) == (10, 10)
    card = deck["cards"][0]["id"]
    reviewed = await client.post(
        url(lecture_id, f"flashcards/{card}/reviews"),
        json={"rating": "good"},
        headers=w.student.headers,
    )
    assert reviewed.status_code == 201, reviewed.text
    assert reviewed.json()["interval_days"] == 1.0

    deck = (await client.get(study, headers=w.student.headers)).json()
    assert deck["due"] == 9
    assert deck["cards"][-1]["id"] == card
    assert deck["cards"][-1]["reps"] == 1
    # Another student's schedule is their own.
    other = (await client.get(study, headers=w.teacher.headers)).json()
    assert other["due"] == 10

    unknown = await client.post(
        url(lecture_id, f"flashcards/{uuid.uuid4()}/reviews"),
        json={"rating": "good"},
        headers=w.student.headers,
    )
    assert unknown.status_code == 404
    bad = await client.post(
        url(lecture_id, f"flashcards/{card}/reviews"),
        json={"rating": "perfect"},
        headers=w.student.headers,
    )
    assert bad.status_code == 422


def test_schedule_grows_with_good_answers_and_resets_on_again() -> None:
    now = datetime(2026, 12, 9, tzinfo=UTC)
    first = schedule(None, "good", now)
    assert (first.interval_days, first.reps) == (1.0, 1)
    second = schedule(CardState(first.interval_days, first.ease, first.reps), "good", now)
    assert second.interval_days == 3.0
    third = schedule(CardState(second.interval_days, second.ease, second.reps), "good", now)
    assert third.interval_days == pytest.approx(7.5)
    lapse = schedule(CardState(third.interval_days, third.ease, third.reps), "again", now)
    assert lapse.reps == 0
    assert lapse.due_at - now == timedelta(minutes=10)
    assert lapse.ease == pytest.approx(2.3)
    easy = schedule(None, "easy", now)
    assert (easy.interval_days, easy.ease) == (3.0, 2.65)
    capped = schedule(CardState(300, 2.5, 9), "good", now)
    assert capped.interval_days == 365.0


# --- Answer validation ---------------------------------------------------------------


LINES = [Line(seq, seq * 1000, f"Ligne {seq}.") for seq in range(10, 20)]


def test_outline_always_covers_every_line_in_order() -> None:
    garbage = {"sections": [{"title": "B", "seq_from": 15}, {"title": "A", "seq_from": 12}, 7]}
    sections = sections_from(garbage, LINES)
    assert [(title, [line.seq for line in lines]) for title, lines in sections] == [
        ("A", [10, 11, 12, 13, 14]),
        ("B", [15, 16, 17, 18, 19]),
    ]
    assert [len(lines) for _t, lines in sections_from("nonsense", LINES)] == [10]


def test_blocks_without_a_valid_citation_are_dropped() -> None:
    answer = {
        "blocks": [
            {"kind": "definition", "text": "Cited.", "sources": [12, 12, 99], "uncertain": False},
            {"kind": "definition", "text": "Invented.", "sources": [99]},
            {"kind": "poem", "text": "Odd kind.", "sources": [13], "uncertain": True},
            {"kind": "example", "text": "  ", "sources": [14]},
        ]
    }
    ids = iter(["b1", "b2"])
    blocks = blocks_from(answer, {line.seq for line in LINES}, lambda _p: next(ids))
    assert [(b.text, b.sources, b.kind, b.uncertain) for b in blocks] == [
        ("Cited.", [12], "definition", False),
        ("Odd kind.", [13], "key_point", True),
    ]
    assert blocks[1].flagged


def test_items_the_fact_check_skipped_count_as_partial() -> None:
    first, second = Checked(id="b1", text="x"), Checked(id="b2", text="y")
    card: dict[str, Any] = {"question": "q", "answer": "a", "sources": [1]}
    apply_verdicts(
        {"verdicts": [{"id": "b1", "verdict": "supported", "reason": "fine"}]},
        {"b1": first, "b2": second, "c0": card},
    )
    assert (first.verdict, first.reason) == ("supported", None)
    assert (second.verdict, second.reason, second.flagged) == ("partial", NO_ANSWER, True)
    assert card["verdict"] == "partial"


# --- Ollama --------------------------------------------------------------------------


async def test_ollama_asks_for_json_matching_the_schema() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "message": {"content": '{"blocks": []}'},
                "prompt_eval_count": 120,
                "eval_count": 8,
            },
        )

    llm = OllamaLLM(
        "http://ollama.test/",
        "qwen2.5:7b",
        context_tokens=8192,
        transport=httpx.MockTransport(handler),
    )
    try:
        answer, usage = await llm.complete_json(
            "section", system="sys", user="[S0001 00:01] a", schema={"type": "object"}
        )
    finally:
        await llm.aclose()
    assert answer == {"blocks": []}
    assert (usage.input_tokens, usage.output_tokens) == (120, 8)
    assert llm.model == "ollama/qwen2.5:7b"
    (body,) = seen
    assert body["format"] == {"type": "object"}
    assert body["options"] == {"temperature": 0, "num_ctx": 8192}
    assert body["stream"] is False


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(200, json={"message": {"content": "not json"}}),
        httpx.Response(200, json={"nothing": True}),
    ],
)
async def test_ollama_failures_become_llm_errors(response: httpx.Response) -> None:
    llm = OllamaLLM("http://ollama.test", "m", transport=httpx.MockTransport(lambda _r: response))
    try:
        with pytest.raises(LLMError):
            await llm.complete_json("outline", system="s", user="u", schema={})
    finally:
        await llm.aclose()


def test_the_job_runner_loads_every_table() -> None:
    """The worker never imports the API routers: foreign keys must still resolve."""
    code = "; ".join(
        [
            "from lecture_assistant.jobs.runner import run_due",
            "from lecture_assistant.core.db import Base",
            "assert {'users', 'materials', 'flashcard_reviews'} <= set(Base.metadata.tables)",
        ]
    )
    subprocess.run([sys.executable, "-c", code], check=True)  # noqa: S603


def test_summary_text_drops_a_copied_sources_suffix() -> None:
    assert SOURCES_SUFFIX.sub("", "Bases have one size. (sources: 1, 2)") == "Bases have one size."
    assert SOURCES_SUFFIX.sub("", "Keep (this) text") == "Keep (this) text"
