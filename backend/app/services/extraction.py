"""Orchestration of §5 steps 3–7 for one uploaded form (Phase 7).

Reads the stored scan, runs the local engine in a worker thread, records the
`preprocess`, `extract` and `validate` stages in `processing_status`, validates and
assembles the draft with the uploader's branch (D13), and appends the result to
`extracted_data`. It never approves a customer or triggers RPA (step 8 is Phase 8).
"""

from __future__ import annotations

import anyio

from app.core.storage import StorageBackend
from app.models.enums import PipelineStage, RecordStatus, StageState
from app.services.engine import (
    EngineContractError,
    ExtractionEngine,
    ExtractionEngineError,
)
from app.services.extraction_validation import parse_engine_result, validate_extraction
from app.services.extractions import ExtractionRepository, ExtractionRow
from app.services.forms import FormRepository
from app.services.users import UserPublic


class FormNotFoundError(Exception):
    """The form does not exist or is outside the viewer's scope."""


class FormAlreadyVerifiedError(Exception):
    """The form has already been approved or rejected and is closed to extraction."""


class ExtractionFailedError(Exception):
    """Validation or persistence failed after the engine returned a result."""


def _message(value: object, limit: int = 500) -> str | None:
    if value is None:
        return None
    return str(value)[:limit]


async def _fail_stages(
    forms: FormRepository,
    form_id: str,
    stages: tuple[PipelineStage, ...],
    message: str | None,
) -> None:
    for stage in stages:
        await forms.finish_stage(
            form_id, stage, state=StageState.FAILED, message=message
        )


class ExtractionService:
    def __init__(
        self,
        forms: FormRepository,
        extractions: ExtractionRepository,
        storage: StorageBackend,
        engine: ExtractionEngine,
    ) -> None:
        self._forms = forms
        self._extractions = extractions
        self._storage = storage
        self._engine = engine

    async def _read_image(self, key: str) -> bytes:
        return b"".join([chunk async for chunk in self._storage.stream(key)])

    async def run(self, viewer: UserPublic, form_id: str) -> ExtractionRow:
        row = await self._forms.get_row(viewer, form_id)
        if row is None:
            raise FormNotFoundError(form_id)
        if row.status is not RecordStatus.DRAFT:
            raise FormAlreadyVerifiedError(form_id)
        file = await self._forms.get_file(viewer, form_id)
        if file is None:
            raise FormNotFoundError(form_id)

        await self._forms.start_stage(form_id, PipelineStage.PREPROCESS)
        await self._forms.start_stage(form_id, PipelineStage.EXTRACT)

        try:
            image = await self._read_image(file.key)
        except Exception as exc:
            message = f"The stored scan could not be read ({type(exc).__name__})"
            await _fail_stages(
                self._forms,
                form_id,
                (PipelineStage.PREPROCESS, PipelineStage.EXTRACT),
                message,
            )
            raise ExtractionFailedError(message) from exc

        try:
            raw = await anyio.to_thread.run_sync(self._engine.extract, image)
        except ExtractionEngineError as exc:
            await _fail_stages(
                self._forms,
                form_id,
                (PipelineStage.PREPROCESS, PipelineStage.EXTRACT),
                _message(exc),
            )
            raise
        except Exception as exc:
            message = f"Extraction engine failed ({type(exc).__name__})"
            await _fail_stages(
                self._forms,
                form_id,
                (PipelineStage.PREPROCESS, PipelineStage.EXTRACT),
                message,
            )
            raise ExtractionFailedError(message) from exc

        try:
            parsed = parse_engine_result(raw)
        except EngineContractError as exc:
            await self._forms.finish_stage(
                form_id,
                PipelineStage.PREPROCESS,
                state=StageState.DONE,
                message="engine returned an image result",
            )
            await _fail_stages(
                self._forms,
                form_id,
                (PipelineStage.EXTRACT,),
                _message(exc),
            )
            raise

        page = parsed.image.get("page") if isinstance(parsed.image, dict) else None
        page_method = "unknown"
        alignment = None
        if isinstance(page, dict):
            page_method = str(page.get("method", "unknown"))[:40]
            alignment = page.get("confidence")
        await self._forms.finish_stage(
            form_id,
            PipelineStage.PREPROCESS,
            state=StageState.DONE,
            message=_message(f"frame={page_method} alignment={alignment}"),
        )
        await self._forms.finish_stage(
            form_id,
            PipelineStage.EXTRACT,
            state=StageState.DONE,
            message=_message(
                f"engine={parsed.engine_version} template={parsed.template_version}"
            ),
        )

        await self._forms.start_stage(form_id, PipelineStage.VALIDATE)
        try:
            validated = validate_extraction(parsed, uploader_branch=row.branch)
        except Exception as exc:
            await self._forms.finish_stage(
                form_id,
                PipelineStage.VALIDATE,
                state=StageState.FAILED,
                message=f"Validation failed ({type(exc).__name__})",
            )
            raise ExtractionFailedError(
                f"Validation failed ({type(exc).__name__})"
            ) from exc

        errors = sum(1 for issue in validated.validation.issues if issue.severity.value == "error")
        warnings = sum(
            1 for issue in validated.validation.issues if issue.severity.value == "warning"
        )
        validate_message = (
            "passed"
            if validated.validation.passed
            else (
                f"{errors} error(s), {warnings} warning(s), "
                f"{len(validated.validation.missing_fields)} missing"
            )
        )
        await self._forms.finish_stage(
            form_id,
            PipelineStage.VALIDATE,
            state=StageState.DONE,
            message=_message(validate_message),
        )

        try:
            return await self._extractions.save(
                form_id=form_id,
                fields=validated.fields,
                confidence=parsed.confidence,
                nrc_digits=parsed.nrc_digits,
                warnings=parsed.warnings,
                validation=validated.validation,
                template_version=parsed.template_version,
                engine_version=parsed.engine_version,
                image=parsed.image,
                field_boxes=parsed.field_boxes,
                timings_ms=parsed.timings_ms,
            )
        except Exception as exc:
            raise ExtractionFailedError(
                f"Extraction result could not be stored ({type(exc).__name__})"
            ) from exc

__all__ = [
    "ExtractionFailedError",
    "ExtractionService",
    "FormAlreadyVerifiedError",
    "FormNotFoundError",
]
