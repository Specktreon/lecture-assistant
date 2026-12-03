import pytest

from asr_bakeoff.metrics import cer, normalize, percentile, term_recall, wer


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Hello, World!", "hello world"),
        ("L’apprentissage profond", "l apprentissage profond"),
        ("l'apprentissage", "l apprentissage"),
        ("multi-layer  perceptron.", "multi layer perceptron"),
        ("Réseau de neurones", "réseau de neurones"),
    ],
)
def test_normalize(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


def test_wer_ignores_case_and_punctuation() -> None:
    assert wer("The cat sat.", "the cat sat") == 0.0


def test_wer_counts_substitution() -> None:
    assert wer("a b c d", "a b x d") == pytest.approx(0.25)


def test_cer_counts_characters() -> None:
    assert cer("abcd", "abxd") == pytest.approx(0.25)


def test_empty_reference() -> None:
    assert wer("", "") == 0.0
    assert wer("", "noise") == 1.0


def test_term_recall_counts_occurrences() -> None:
    ref = "Backpropagation is key. We use backpropagation and the learning rate."
    hyp = "back propagation is key. we use backpropagation and the learning rate."

    assert term_recall(ref, hyp, ["backpropagation", "learning rate"]) == pytest.approx(2 / 3)


def test_term_recall_none_when_no_term_occurs() -> None:
    assert term_recall("hello", "hello", ["gradient"]) is None


def test_term_recall_needs_whole_words() -> None:
    assert term_recall("rate", "rates", ["rate"]) == 0.0


def test_percentile() -> None:
    assert percentile([1.0, 2.0, 3.0, 4.0], 50) == pytest.approx(2.5)
    assert percentile([], 95) is None
