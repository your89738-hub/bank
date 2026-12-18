"""Adapter for the local structured-extraction engine (§5 steps 3–4, D39/D40).

The engine lives in `ai-engine/pipeline/` and is local-only. It is imported lazily so a
missing engine directory or optional CV dependency never breaks authentication or the
other backend routes, and tests can substitute a fake engine through FastAPI overrides.
No external Cloud AI API is involved (§8).
"""

from __future__ import annotations

import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from app.core.config import settings


class ExtractionEngineError(Exception):
    """Base class for failures in the extraction boundary."""


class EngineInputError(ExtractionEngineError):
    """The uploaded bytes could not be decoded as a form image (user-correctable)."""


class EngineFailure(ExtractionEngineError):
    """The local engine is missing, crashed or returned an unsupported result."""


class EngineContractError(ExtractionEngineError):
    """The engine result does not match the Phase 6 output contract."""


class ExtractionEngine(ABC):
    """What the backend needs from the local AI engine."""

    @abstractmethod
    def extract(self, image: bytes) -> dict[str, Any]:
        """Return the JSON-serialisable Phase 6 result dictionary for one form image."""

    def capture_training_samples(
        self, image: bytes, fields: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Return optional D50 capture candidates; the default engine has none."""
        del image, fields
        return []

    def warm_up(self) -> None:
        """Optional preloading hook; local inference is loaded lazily by default."""


def load_local_extract_form(engine_dir: Path):
    """Import `pipeline.extract.extract_form` from the configured monorepo directory."""
    if not engine_dir.is_dir():
        raise EngineFailure("AI engine directory was not found; check OPENFLOW_AI_ENGINE_DIR")
    resolved = str(engine_dir.resolve())
    if resolved not in sys.path:
        # Append rather than prepend so a future installed package takes precedence.
        sys.path.append(resolved)
    try:
        from pipeline.extract import extract_form
    except Exception as exc:
        raise EngineFailure(
            f"AI engine could not be loaded ({type(exc).__name__})"
        ) from exc
    return extract_form


class LocalExtractionEngine(ExtractionEngine):
    """Runs the Phase 6 pipeline in-process on CPU."""

    def __init__(self, engine_dir: Path | str | None = None) -> None:
        self._engine_dir = (
            Path(engine_dir).expanduser().resolve()
            if engine_dir is not None
            else settings.ai_engine_path
        )

    @property
    def engine_dir(self) -> Path:
        return self._engine_dir

    def extract(self, image: bytes) -> dict[str, Any]:
        extract_form = load_local_extract_form(self._engine_dir)
        try:
            result = extract_form(image)
        except Exception as exc:
            if type(exc).__name__ == "ImageDecodeError":
                raise EngineInputError(
                    "The stored image could not be decoded by the extraction engine"
                ) from exc
            raise EngineFailure(
                f"Extraction engine failed ({type(exc).__name__})"
            ) from exc
        to_dict = getattr(result, "to_dict", None)
        if not callable(to_dict):
            raise EngineFailure("Extraction engine returned an unsupported result")
        payload = to_dict()
        if not isinstance(payload, dict):
            raise EngineFailure("Extraction engine returned an unsupported result")
        return payload

    def capture_training_samples(
        self, image: bytes, fields: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Preprocess the scan and crop verified fields for the D50 training pool."""
        if str(self._engine_dir.resolve()) not in sys.path:
            sys.path.append(str(self._engine_dir.resolve()))
        try:
            from pipeline.training_capture import capture_training_samples
        except Exception as exc:
            raise EngineFailure(
                f"Training capture could not be loaded ({type(exc).__name__})"
            ) from exc
        try:
            candidates = capture_training_samples(image, fields)
        except Exception as exc:
            raise EngineFailure(
                f"Training capture failed ({type(exc).__name__})"
            ) from exc
        if not isinstance(candidates, list):
            raise EngineFailure("Training capture returned an unsupported result")
        return candidates


__all__ = [
    "EngineContractError",
    "EngineFailure",
    "EngineInputError",
    "ExtractionEngine",
    "ExtractionEngineError",
    "LocalExtractionEngine",
    "load_local_extract_form",
]
