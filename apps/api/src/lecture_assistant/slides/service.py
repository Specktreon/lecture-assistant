"""Reading slide text from a PDF and turning it into AI context (ADR 0030).

Slides help two steps: Whisper gets their distinctive terms as a vocabulary hint, and
the study-material prompts get the pages closest to each section. Every note must
still cite transcript lines; slides are context, never a source on their own.
"""

import io
import logging
import re
import uuid
from collections import Counter
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.slides.models import LectureSlides

logger = logging.getLogger(__name__)

MAX_PAGES = 300
PAGE_TEXT_CHARS = 3000
PROMPT_CHARS = 600  # Whisper reads at most ~224 tokens of prompt
CONTEXT_PAGES = 2
CONTEXT_CHARS = 1500
WORD = re.compile(r"[^\W\d_][\w'-]{2,}", re.UNICODE)


class InvalidSlidesError(Exception):
    """Not a readable PDF (corrupt, encrypted, or not a PDF at all)."""


def read_pages(data: bytes) -> list[str]:
    """The text of each page, whitespace collapsed. Raises `InvalidSlidesError`."""
    # Imported here: only the API needs it, and it is slow to import.
    from pypdf import PdfReader  # noqa: PLC0415
    from pypdf.errors import PdfReadError  # noqa: PLC0415

    if not data.startswith(b"%PDF-"):
        raise InvalidSlidesError("not-a-pdf")
    try:
        reader = PdfReader(io.BytesIO(data))
        encrypted = reader.is_encrypted
        count = 0 if encrypted else len(reader.pages)
        texts = [] if encrypted or count > MAX_PAGES else [p.extract_text() for p in reader.pages]
    except (PdfReadError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise InvalidSlidesError(type(exc).__name__) from None
    if encrypted:
        raise InvalidSlidesError("encrypted")
    if count > MAX_PAGES:
        raise InvalidSlidesError("too-many-pages")
    return [" ".join((text or "").split())[:PAGE_TEXT_CHARS] for text in texts]


async def slides_for(db: AsyncSession, lecture_id: uuid.UUID) -> LectureSlides | None:
    return await db.scalar(select(LectureSlides).where(LectureSlides.lecture_id == lecture_id))


def _words(text: str) -> list[str]:
    return [word.lower() for word in WORD.findall(text)]


def vocabulary_prompt(pages: Sequence[str]) -> str | None:
    """A short glossary for Whisper: each page's title line plus the terms the slides
    use most, so names and technical words are spelled as the teacher writes them."""
    if not any(pages):
        return None
    titles: list[str] = []
    for page in pages:
        title = " ".join(page.split()[:8])
        if title and title not in titles:
            titles.append(title)
    counts = Counter(word for page in pages for word in set(_words(page)) if len(word) > 4)
    terms = [word for word, _ in counts.most_common(40)]
    prompt = ". ".join(titles)
    if terms:
        prompt += ". Terms: " + ", ".join(terms)
    return prompt[:PROMPT_CHARS].rsplit(" ", 1)[0] if len(prompt) > PROMPT_CHARS else prompt


def relevant_pages(pages: Sequence[str], text: str, limit: int = CONTEXT_PAGES) -> list[int]:
    """1-based numbers of the pages sharing the most words with `text`, best first."""
    wanted = set(_words(text))
    scored = []
    for number, page in enumerate(pages, start=1):
        overlap = len(wanted & set(_words(page)))
        if overlap >= 2:
            scored.append((overlap, -number))
    scored.sort(reverse=True)
    return [-number for _, number in scored[:limit]]


def slide_context(pages: Sequence[str], numbers: Sequence[int]) -> str:
    """The chosen pages as prompt text: `[Slide 3] ...`, capped in length."""
    parts = [f"[Slide {n}] {pages[n - 1]}" for n in numbers if pages[n - 1]]
    return "\n".join(parts)[:CONTEXT_CHARS]
