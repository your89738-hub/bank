from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from pipeline.handwriting import HandwritingRecognizer
from training.bootstrap_english_model import (
    build_english_dataset,
    discover_latin_fonts,
    english_vocabulary,
    main,
)


def test_english_vocabulary_is_blank_first_then_latin_and_space() -> None:
    vocabulary = english_vocabulary(("Aung", "Kyaw 1"))
    assert vocabulary[0] == ""
    assert "A" in vocabulary and "u" in vocabulary and "1" in vocabulary
    assert vocabulary[-1] == " "
    assert len(vocabulary) == len(set(vocabulary))


def test_english_dataset_windows_and_labels_align() -> None:
    fonts = discover_latin_fonts()
    if not fonts:
        pytest.skip("no Latin system font available")
    words = ("Aung", "Kyaw")
    vocabulary = english_vocabulary(words)
    x, y, lines = build_english_dataset(
        [fonts[0]], words, variants=1, vocabulary=vocabulary, seed=1
    )
    assert lines == 2
    assert x.shape[1] == 512
    assert y.shape[0] == x.shape[0]
    assert set(np.unique(y)) <= set(range(len(vocabulary)))
    with pytest.raises(ValueError):
        build_english_dataset([], words)


def test_english_bootstrap_writes_a_loadable_latin_model(tmp_path: Path) -> None:
    if not discover_latin_fonts():
        pytest.skip("no Latin system font available")
    output = tmp_path / "english.npz"
    assert main(["--output", str(output), "--epochs", "2", "--hidden", "8", "--variants", "1"]) == 0
    assert output.is_file()
    recognizer = HandwritingRecognizer(output)
    assert recognizer.vocabulary[0] == ""
    assert "A" in recognizer.vocabulary
    probabilities = recognizer.predict_proba(np.zeros((2, 512), dtype=np.float32))
    assert probabilities.shape == (2, len(recognizer.vocabulary))
    assert np.allclose(probabilities.sum(axis=1), 1.0, atol=1e-5)
