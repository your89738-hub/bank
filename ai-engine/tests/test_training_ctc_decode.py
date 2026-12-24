from __future__ import annotations

import numpy as np
import pytest

from training.ctc_decode import beam_search_decode, greedy_decode
from training.schedule import learning_rate_for_epoch

VOCABULARY = ["", "a", "b", " "]


def _probabilities(rows: list[list[float]]) -> np.ndarray:
    return np.asarray(rows, dtype=np.float64)


def test_greedy_collapses_repeats_and_drops_blank() -> None:
    matrix = _probabilities(
        [
            [0.1, 0.9, 0.0, 0.0],
            [0.1, 0.9, 0.0, 0.0],
            [0.8, 0.1, 0.1, 0.0],
            [0.05, 0.05, 0.9, 0.0],
        ]
    )
    text, confidence = greedy_decode(matrix, VOCABULARY)
    assert text == "ab"
    assert confidence == pytest.approx(0.9)


def test_greedy_handles_blank_only_and_empty() -> None:
    assert greedy_decode(_probabilities([[1.0, 0.0, 0.0, 0.0]]), VOCABULARY) == ("", 0.0)
    assert greedy_decode(np.zeros((0, 4)), VOCABULARY) == ("", 0.0)


def test_greedy_space_symbol() -> None:
    matrix = _probabilities(
        [[0.1, 0.8, 0.0, 0.1], [0.1, 0.0, 0.0, 0.9], [0.1, 0.0, 0.8, 0.1]]
    )
    text, _ = greedy_decode(matrix, VOCABULARY)
    assert text == "a b"


def test_beam_width_one_matches_greedy() -> None:
    rng = np.random.default_rng(7)
    raw = rng.random((9, len(VOCABULARY)))
    matrix = raw / raw.sum(axis=1, keepdims=True)
    greedy_text, _ = greedy_decode(matrix, VOCABULARY)
    beam_text, _ = beam_search_decode(matrix, VOCABULARY, beam_width=1)
    assert beam_text == greedy_text


def test_beam_search_keeps_repeated_letters_separated_by_blank() -> None:
    matrix = _probabilities(
        [
            [0.1, 0.9, 0.0, 0.0],
            [0.8, 0.2, 0.0, 0.0],
            [0.1, 0.9, 0.0, 0.0],
        ]
    )
    text, confidence = beam_search_decode(matrix, VOCABULARY, beam_width=5)
    assert text == "aa"
    assert 0.0 < confidence <= 1.0


def test_beam_search_finds_higher_probability_prefix_than_greedy() -> None:
    # Greedy follows the per-frame argmax ("ab" = 0.16). The prefix "a" collects
    # 0.4*0.35 (a, blank) + 0.4*0.25 (a, a) + 0.35*0.25 (blank, a) = 0.3275.
    matrix = _probabilities(
        [
            [0.35, 0.40, 0.25, 0.0],
            [0.35, 0.25, 0.40, 0.0],
        ]
    )
    greedy_text, _ = greedy_decode(matrix, VOCABULARY)
    beam_text, beam_score = beam_search_decode(matrix, VOCABULARY, beam_width=5)
    assert greedy_text == "ab"
    assert beam_text == "a"
    assert beam_score == pytest.approx(0.3275)


def test_beam_search_handles_unnormalised_and_degenerate_input() -> None:
    matrix = _probabilities([[1.0, 3.0, 0.0, 0.0], [0.0, 0.0, 0.0, 2.0]])
    text, confidence = beam_search_decode(matrix, VOCABULARY, beam_width=3)
    assert text == "a "
    assert 0.0 < confidence <= 1.0
    assert beam_search_decode(np.zeros((0, 4)), VOCABULARY) == ("", 0.0)
    assert beam_search_decode(np.zeros((2, 4)), VOCABULARY) == ("", 0.0)


def test_learning_rate_warmup_and_cosine_decay() -> None:
    assert learning_rate_for_epoch(1e-3, 1, 10, warmup_epochs=2) == pytest.approx(5e-4)
    assert learning_rate_for_epoch(1e-3, 2, 10, warmup_epochs=2) == pytest.approx(1e-3)
    middle = learning_rate_for_epoch(1e-3, 6, 10, warmup_epochs=2)
    assert 1e-3 * 0.02 < middle < 1e-3
    assert learning_rate_for_epoch(1e-3, 10, 10, warmup_epochs=2) == pytest.approx(2e-5)
    # Clamping and no-warmup cases stay monotonic and bounded.
    assert learning_rate_for_epoch(1e-3, 99, 10, warmup_epochs=2) == pytest.approx(2e-5)
    first = learning_rate_for_epoch(1e-3, 1, 10)
    assert 8e-4 < first <= 1e-3
    with pytest.raises(ValueError):
        learning_rate_for_epoch(0.0, 1, 10)
