from __future__ import annotations

from training.metrics import (
    aggregate_character_error_rate,
    character_error_rate,
    edit_distance,
    exact_match_accuracy,
    word_error_rate,
)


def test_edit_distance_and_rates() -> None:
    assert edit_distance("abc", "abc") == 0
    assert edit_distance("abc", "abd") == 1
    assert edit_distance("", "abc") == 3
    assert edit_distance("abcd", "") == 4
    assert edit_distance(["a", "b"], ["a"]) == 1
    assert character_error_rate("abcd", "abxd") == 0.25
    assert character_error_rate("", "") == 0.0
    assert character_error_rate("", "x") == 1.0
    assert word_error_rate("a b c", "a x c") == 1 / 3
    assert word_error_rate("", "") == 0.0
    assert word_error_rate("", "x") == 1.0


def test_aggregate_cer_weights_by_reference_length() -> None:
    assert aggregate_character_error_rate([]) is None
    assert aggregate_character_error_rate([("abcd", "abxd"), ("ab", "ab")]) == 0.1667
    assert aggregate_character_error_rate([("", "")]) is None
    assert exact_match_accuracy([]) is None
    assert exact_match_accuracy([("a", "a"), ("b", "c")]) == 0.5
