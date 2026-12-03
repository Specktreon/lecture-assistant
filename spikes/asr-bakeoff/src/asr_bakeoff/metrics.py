"""Scoring: WER/CER on normalized text, glossary-term recall, latency percentiles."""

import re
import unicodedata
from collections.abc import Sequence

import jiwer
import numpy as np

# Apostrophes (' ` U+2019 U+00B4) and dashes (- U+2010 U+2011 U+2013 U+2014).
_APOSTROPHES_AND_DASHES = re.compile("['`’´\\-‐‑–—]")  # noqa: RUF001
_NOT_WORD_OR_SPACE = re.compile(r"[^\w\s]")
_SPACES = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Same normalization for reference and hypothesis.

    NFKC, lowercase, apostrophes and dashes become spaces (so French "l'apprentissage"
    with a typographic apostrophe match, and "multi-layer" matches "multi layer"), other
    punctuation is removed, whitespace collapsed. Accents are kept: they change words.
    """
    text = unicodedata.normalize("NFKC", text).lower()
    text = _APOSTROPHES_AND_DASHES.sub(" ", text)
    text = _NOT_WORD_OR_SPACE.sub("", text)
    return _SPACES.sub(" ", text).strip()


def wer(reference: str, hypothesis: str) -> float:
    ref, hyp = normalize(reference), normalize(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return float(jiwer.wer(ref, hyp))


def cer(reference: str, hypothesis: str) -> float:
    ref, hyp = normalize(reference), normalize(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return float(jiwer.cer(ref, hyp))


def _count(term: str, text: str) -> int:
    return len(re.findall(rf"(?<!\w){re.escape(term)}(?!\w)", text))


def term_recall(reference: str, hypothesis: str, terms: Sequence[str]) -> float | None:
    """Share of glossary-term occurrences in the reference that the hypothesis also has.

    Terms absent from the reference are ignored. None when no term occurs at all.
    """
    ref, hyp = normalize(reference), normalize(hypothesis)
    expected = found = 0
    for raw in terms:
        term = normalize(raw)
        if not term:
            continue
        in_ref = _count(term, ref)
        expected += in_ref
        found += min(in_ref, _count(term, hyp))
    return found / expected if expected else None


def percentile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    return float(np.percentile(np.asarray(values, dtype=float), q))
