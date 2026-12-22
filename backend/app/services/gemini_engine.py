"""Optional Gemini vision assist for extraction (D52).

D52 amends D6/D18/A8 for one bank-authorised deployment: Gemini may read the form,
but only the small per-field crops of the canonical template page are sent - never
the whole scan, never the raw uploaded file. The local engine remains the fallback
(and the only engine when the assist is disabled), and every suggestion still goes
through mandatory human verification.

The key is a secret from the environment/secret store. It is sent in the
`x-goog-api-key` header, never in a URL, and is never logged or echoed in errors.
"""

from __future__ import annotations

import base64
import json
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any, Protocol

from app.core.config import settings
from app.models.customer import ExtractedFields
from app.models.fields import (
    FIELD_LABELS,
    FIELD_ORDER,
    HANDWRITING_FIELDS,
    is_machine_capable,
)
from app.services.engine import (
    EngineFailure,
    EngineInputError,
    ExtractionEngine,
    LocalExtractionEngine,
)

ENGINE_VERSION_SUFFIX = "+gemini"
PROMPT_VERSION = "gemini-crops-v1"
MAX_LABEL_LENGTH = 300
NRC_GROUP_FIELDS = {"nrc_township": "township", "nrc_serial": "serial"}


@dataclass(frozen=True)
class FieldCrop:
    """One template field crop sent as an inline image."""

    field: str
    kind: str
    label: str
    mime_type: str
    data: bytes
    box: dict[str, int]
    options: tuple[str, ...] = ()
    min_digits: int = 0
    max_digits: int = 0


class GeminiClientError(Exception):
    """The Gemini request or response failed; details never contain the key."""


class GeminiVisionClient(Protocol):
    """Minimal client surface so tests can run without any network access."""

    def read_fields(
        self, crops: Sequence[FieldCrop], *, model: str
    ) -> Mapping[str, Any]: ...


def _field_prompt_line(index: int, crop: FieldCrop) -> str:
    if crop.kind == "checkbox_group":
        detail = "checkbox; allowed values: " + ", ".join(crop.options)
    elif crop.kind == "date_digits":
        detail = "date digits; return YYYY-MM-DD"
    elif crop.kind == "integer_digits":
        detail = "integer digits; return a whole number"
    elif crop.kind == "digit_cells":
        detail = "digit string"
    elif crop.kind == "nrc_digits":
        detail = "NRC digit group; digits only"
    else:
        detail = "handwritten Myanmar text; it will be verified by a human"
    return f"{index}. {crop.field} ({crop.label}) - {detail}"


def build_prompt(crops: Sequence[FieldCrop]) -> str:
    lines = [
        "You are reading field crops from one scanned Myanmar bank account-opening form.",
        "Each image is a single field crop, in the same order as this list.",
        "Read only what is visibly written inside that crop; never guess or invent.",
        "",
        "Fields:",
        *(_field_prompt_line(index, crop) for index, crop in enumerate(crops, start=1)),
        "",
        "Return only one JSON object of this shape:",
        '{"fields": {"<field name>": {"value": <string or number>, "confidence": <0..1>}}}',
        "Rules:",
        "- Omit a field (or use null) when its crop is blank or unreadable.",
        "- confidence is your own certainty between 0 and 1.",
        "- Checkbox values must be exactly one of the listed allowed values.",
        "- Dates must be YYYY-MM-DD, digits must be digits, integers must be whole numbers.",
        "- Do not add any other keys.",
    ]
    return "\n".join(lines)


def _response_text(payload: Mapping[str, Any]) -> str:
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise GeminiClientError("Gemini returned no candidates")
    content = candidates[0].get("content") if isinstance(candidates[0], Mapping) else None
    parts = content.get("parts") if isinstance(content, Mapping) else None
    if not isinstance(parts, list):
        raise GeminiClientError("Gemini returned an unsupported response")
    texts = [
        str(part["text"])
        for part in parts
        if isinstance(part, Mapping) and isinstance(part.get("text"), str)
    ]
    if not texts:
        raise GeminiClientError("Gemini returned no text content")
    return "".join(texts)


def parse_response_text(text: str) -> Mapping[str, Any]:
    """Parse the model's JSON text, tolerating a fenced code block."""
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise GeminiClientError("Gemini returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise GeminiClientError("Gemini JSON must be an object")
    return data


class HttpGeminiClient:
    """Thin stdlib REST client for `generateContent` (no SDK, no network in tests)."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout: float = 45.0,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    def build_request(
        self, crops: Sequence[FieldCrop], *, model: str
    ) -> urllib.request.Request:
        if not self._api_key.strip():
            raise GeminiClientError("Gemini API key is not configured")
        if not model.strip():
            raise GeminiClientError("Gemini model is not configured")
        if not self._base_url.startswith("https://"):
            raise GeminiClientError("Gemini API base must use https")
        parts: list[dict[str, Any]] = [{"text": build_prompt(crops)}]
        for crop in crops:
            parts.append(
                {
                    "inline_data": {
                        "mime_type": crop.mime_type,
                        "data": base64.b64encode(crop.data).decode("ascii"),
                    }
                }
            )
        body = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": 0.0,
                "responseMimeType": "application/json",
            },
        }
        return urllib.request.Request(
            f"{self._base_url}/models/{model}:generateContent",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self._api_key,
            },
            method="POST",
        )

    def read_fields(
        self, crops: Sequence[FieldCrop], *, model: str
    ) -> Mapping[str, Any]:
        request = self.build_request(crops, model=model)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise GeminiClientError(f"Gemini request failed (HTTP {exc.code})") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise GeminiClientError(
                f"Gemini request failed ({type(exc).__name__})"
            ) from exc
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GeminiClientError("Gemini returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise GeminiClientError("Gemini response must be an object")
        return parse_response_text(_response_text(payload))


@dataclass(frozen=True)
class _RequestedField:
    name: str
    kind: str
    label: str
    options: tuple[str, ...] = ()
    min_digits: int = 0
    max_digits: int = 0
    boxes: tuple[Any, ...] = field(default=())


def _union_box(boxes: Sequence[Any]) -> dict[str, int]:
    x0 = min(box.x for box in boxes)
    y0 = min(box.y for box in boxes)
    x1 = max(box.x2 for box in boxes)
    y1 = max(box.y2 for box in boxes)
    return {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}


def _requested_fields(
    template: Any, template_version: str, *, include_checkboxes: bool = True
) -> list[_RequestedField]:
    items: list[_RequestedField] = []
    for name, field_def in template.fields.items():
        label = FIELD_LABELS.get(name, field_def.label)
        if name in NRC_GROUP_FIELDS:
            items.append(
                _RequestedField(
                    name=name,
                    kind="nrc_digits",
                    label=label,
                    min_digits=field_def.min_digits,
                    max_digits=field_def.max_digits,
                    boxes=tuple(field_def.cells),
                )
            )
            continue
        if is_machine_capable(name, template_version):
            if field_def.kind == "checkbox_group":
                if not include_checkboxes:
                    continue
                items.append(
                    _RequestedField(
                        name=name,
                        kind=field_def.kind,
                        label=label,
                        options=tuple(value for value, _ in field_def.options),
                        boxes=tuple(box for _, box in field_def.options),
                    )
                )
            else:
                items.append(
                    _RequestedField(
                        name=name,
                        kind=field_def.kind,
                        label=label,
                        min_digits=field_def.min_digits,
                        max_digits=field_def.max_digits,
                        boxes=tuple(field_def.cells),
                    )
                )
            continue
        if (
            field_def.kind == "manual"
            and name in HANDWRITING_FIELDS
            and field_def.box is not None
        ):
            items.append(
                _RequestedField(
                    name=name,
                    kind="handwriting",
                    label=label,
                    boxes=(field_def.box,),
                )
            )
    return items


def _encode_png(roi: Any) -> bytes:
    try:
        from PIL import Image
    except Exception as exc:  # pragma: no cover - Pillow ships with the AI engine
        raise EngineFailure("Image encoding is unavailable") from exc
    buffer = BytesIO()
    Image.fromarray(roi).save(buffer, format="PNG")
    return buffer.getvalue()


def _load_engine_modules(engine_dir: Path) -> tuple[Any, Any, str]:
    if not engine_dir.is_dir():
        raise EngineFailure("AI engine directory was not found; check OPENFLOW_AI_ENGINE_DIR")
    resolved = str(engine_dir.resolve())
    if resolved not in sys.path:
        sys.path.append(resolved)
    try:
        from pipeline.extract import ENGINE_VERSION
        from pipeline.preprocess import preprocess_image
        from pipeline.template import load_template
    except Exception as exc:
        raise EngineFailure(
            f"AI engine could not be loaded ({type(exc).__name__})"
        ) from exc
    return preprocess_image, load_template, ENGINE_VERSION


def _crop_fields(
    canonical: Any,
    requested: Sequence[_RequestedField],
    *,
    max_crops: int,
    max_crop_bytes: int,
) -> list[FieldCrop]:
    crops: list[FieldCrop] = []
    for item in requested:
        if len(crops) >= max_crops:
            break
        boxes = [box for box in item.boxes if box is not None]
        if not boxes:
            continue
        box = _union_box(boxes)
        roi = canonical[
            max(0, box["y"]) : max(0, box["y"] + box["height"]),
            max(0, box["x"]) : max(0, box["x"] + box["width"]),
        ]
        if getattr(roi, "size", 0) == 0:
            continue
        data = _encode_png(roi)
        if len(data) > max_crop_bytes:
            raise EngineFailure("A field crop exceeded the configured Gemini size cap")
        crops.append(
            FieldCrop(
                field=item.name,
                kind=item.kind,
                label=item.label,
                mime_type="image/png",
                data=data,
                box=box,
                options=item.options,
                min_digits=item.min_digits,
                max_digits=item.max_digits,
            )
        )
    if not crops:
        raise EngineFailure("No readable field crops were produced")
    return crops


class GeminiExtractionEngine(ExtractionEngine):
    """Primary Gemini crop reader with the local engine as fallback (D52).

    The crop/assembly logic is provider-neutral; the Roboflow EasyOCR adapter (D53)
    subclasses this and only changes the client call, metadata and value normalisation.
    """

    provider = "gemini"
    method = "gemini_field_crops"
    engine_suffix = ENGINE_VERSION_SUFFIX
    prompt_version = PROMPT_VERSION
    supports_checkboxes = True

    def __init__(
        self,
        client: GeminiVisionClient,
        *,
        model: str,
        engine_dir: Path | str | None = None,
        local_engine: LocalExtractionEngine | None = None,
        fallback: bool = True,
        max_crops: int | None = None,
        max_crop_bytes: int | None = None,
    ) -> None:
        self._client = client
        self._model = model
        self._engine_dir = (
            Path(engine_dir).expanduser().resolve()
            if engine_dir is not None
            else settings.ai_engine_path
        )
        self._local = local_engine
        self._fallback = fallback
        self._max_crops = (
            max(1, settings.gemini_max_field_crops)
            if max_crops is None
            else max(1, max_crops)
        )
        self._max_crop_bytes = (
            max(1, settings.gemini_max_crop_bytes)
            if max_crop_bytes is None
            else max(1, max_crop_bytes)
        )

    @property
    def engine_dir(self) -> Path:
        return self._engine_dir

    def _read_client(self, crops: Sequence[FieldCrop]) -> Mapping[str, Any]:
        try:
            return self._client.read_fields(crops, model=self._model)
        except GeminiClientError as exc:
            raise EngineFailure(
                f"Gemini request failed ({type(exc).__name__})"
            ) from exc

    def _normalise_value(self, crop: FieldCrop, value: Any) -> Any:
        """Provider-specific cleanup before the shared contract checks."""
        del crop
        return value

    def _assemble(
        self,
        *,
        page: Any,
        template: Any,
        crops: Sequence[FieldCrop],
        response: Mapping[str, Any],
        engine_version: str,
        timings: dict[str, float],
    ) -> dict[str, Any]:
        raw_fields = response.get("fields")
        if not isinstance(raw_fields, Mapping):
            raise EngineFailure("Gemini returned an unsupported result")
        allowed = {crop.field: crop for crop in crops}
        alignment = getattr(page, "alignment_confidence", 1.0)
        alignment = 1.0 if alignment is None else max(0.0, min(1.0, float(alignment)))

        fields: dict[str, Any] = {name: None for name in FIELD_ORDER}
        confidence: dict[str, float | None] = {name: None for name in FIELD_ORDER}
        nrc_digits: dict[str, str | None] = {"township": None, "serial": None}
        warnings: list[str] = []

        for name, item in raw_fields.items():
            crop = allowed.get(str(name))
            if crop is None or not isinstance(item, Mapping):
                continue
            value = item.get("value")
            score = item.get("confidence")
            if value is None or value == "":
                continue
            if isinstance(score, bool) or not isinstance(score, (int, float)):
                continue
            if not 0.0 <= float(score) <= 1.0:
                continue
            value = self._normalise_value(crop, value)
            if value is None or value == "":
                continue
            field_confidence = round(float(score) * alignment, 4)

            if crop.kind == "handwriting":
                if not isinstance(value, str):
                    continue
                text = value.strip()
                if not text or len(text) > MAX_LABEL_LENGTH:
                    continue
                fields[name] = text
                confidence[name] = field_confidence
                warnings.append(f"handwriting_suggested:{name}")
                continue

            if crop.kind == "checkbox_group":
                if not isinstance(value, str) or value not in crop.options:
                    continue
                fields[name] = value
                confidence[name] = field_confidence
            elif crop.kind == "date_digits":
                if not isinstance(value, str):
                    continue
                try:
                    parsed = date.fromisoformat(value)
                except ValueError:
                    continue
                if parsed.isoformat() != value:
                    continue
                fields[name] = value
                confidence[name] = field_confidence
            elif crop.kind == "integer_digits":
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    continue
                fields[name] = value
                confidence[name] = field_confidence
            elif crop.kind == "digit_cells":
                if not isinstance(value, str) or not value.isdigit():
                    continue
                fields[name] = value
                confidence[name] = field_confidence
            elif crop.kind == "nrc_digits":
                if not isinstance(value, str) or not value.isdigit():
                    continue
                group = NRC_GROUP_FIELDS[name]
                nrc_digits[group] = value
                previous = confidence["nrc_number"] or 0.0
                confidence["nrc_number"] = max(previous, field_confidence)

        # Drop anything the backend ExtractedFields shape would reject (for example an
        # over-long text), so a model answer can never turn into a 500 contract error.
        while True:
            try:
                ExtractedFields.model_validate(fields)
                break
            except Exception as exc:  # noqa: BLE001 - inspect pydantic errors generically
                errors = getattr(exc, "errors", None)
                locations = [
                    error.get("loc", ())[0]
                    for error in (errors() if callable(errors) else [])
                    if error.get("loc")
                ]
                removed = False
                for name in locations:
                    if isinstance(name, str) and fields.get(name) is not None:
                        fields[name] = None
                        confidence[name] = None
                        removed = True
                if not removed:
                    break
        warnings = [
            warning
            for warning in warnings
            if fields.get(warning.split(":", 1)[1]) is not None
        ]

        detection = dict(page.detection.as_dict())
        page_info = {
            **detection,
            "confidence": detection.get("confidence"),
            "method": self.method,
            "provider": self.provider,
            "model": self._model,
            "prompt_version": self.prompt_version,
            "local_alignment_method": detection.get("method"),
        }
        return {
            "engine_version": f"{engine_version}{self.engine_suffix}",
            "template_id": template.template_id,
            "template_version": template.version,
            "fields": fields,
            "confidence": confidence,
            "nrc_digits": nrc_digits,
            "warnings": warnings,
            "image": {
                "original_size": list(page.original_size),
                "canonical_size": [template.width, template.height],
                "page": page_info,
            },
            "field_boxes": {
                crop.field: {
                    "kind": crop.kind,
                    "box": crop.box,
                    "options": list(crop.options),
                }
                for crop in crops
            },
            "timings_ms": {key: round(value, 2) for key, value in timings.items()},
        }

    def extract(self, image: bytes) -> dict[str, Any]:
        started = time.perf_counter()
        preprocess_image, load_template, engine_version = _load_engine_modules(
            self._engine_dir
        )
        try:
            template = load_template()
        except Exception as exc:
            raise EngineFailure(
                f"AI engine template could not be loaded ({type(exc).__name__})"
            ) from exc
        try:
            page = preprocess_image(image, template)
        except Exception as exc:
            if type(exc).__name__ == "ImageDecodeError":
                raise EngineInputError(
                    "The stored image could not be decoded by the extraction engine"
                ) from exc
            raise EngineFailure(
                f"Extraction engine failed ({type(exc).__name__})"
            ) from exc
        try:
            if page.warnings:
                # Misaligned crops would send the wrong pixels; use the local fail-safe.
                raise EngineFailure("Page alignment was unreliable for field crops")
            requested = _requested_fields(
                template,
                template.version,
                include_checkboxes=self.supports_checkboxes,
            )
            crops = _crop_fields(
                page.canonical,
                requested,
                max_crops=self._max_crops,
                max_crop_bytes=self._max_crop_bytes,
            )
            cropped_at = time.perf_counter()
            response = self._read_client(crops)
            answered_at = time.perf_counter()
            payload = self._assemble(
                page=page,
                template=template,
                crops=crops,
                response=response,
                engine_version=engine_version,
                timings={
                    "crop": (cropped_at - started) * 1000.0,
                    "gemini": (answered_at - cropped_at) * 1000.0,
                    "total": (answered_at - started) * 1000.0,
                },
            )
        except EngineInputError:
            raise
        except EngineFailure:
            if self._fallback and self._local is not None:
                return self._fallback_local(image)
            raise
        return payload

    def _fallback_local(self, image: bytes) -> dict[str, Any]:
        assert self._local is not None  # guarded by the caller
        payload = dict(self._local.extract(image))
        warnings = list(payload.get("warnings") or [])
        warnings.append("gemini_fallback_local")
        payload["warnings"] = warnings
        image_info = payload.get("image")
        if isinstance(image_info, dict):
            page = dict(image_info.get("page") or {})
            page["fallback_from"] = "gemini"
            payload["image"] = {**image_info, "page": page}
        return payload

    def capture_training_samples(
        self, image: bytes, fields: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """D50 capture stays local: it never sends crops anywhere."""
        if self._local is None:
            return []
        return self._local.capture_training_samples(image, fields)


def build_extraction_engine() -> ExtractionEngine:
    """Select a configured cloud assist only when explicitly enabled (D52/D53)."""
    local = LocalExtractionEngine()
    if settings.roboflow_enabled:
        from app.services.roboflow_engine import (
            HttpRoboflowClient,
            RoboflowExtractionEngine,
        )

        roboflow_client = HttpRoboflowClient(
            api_key=settings.roboflow_api_key,
            base_url=settings.roboflow_api_base,
            workspace=settings.roboflow_workspace,
            workflow_id=settings.roboflow_workflow_id,
            timeout=settings.roboflow_timeout_seconds,
        )
        return RoboflowExtractionEngine(
            roboflow_client,
            model=f"{settings.roboflow_workspace}/{settings.roboflow_workflow_id}",
            engine_dir=settings.ai_engine_path,
            local_engine=local,
            fallback=settings.roboflow_fallback_local,
            max_crops=settings.roboflow_max_field_crops,
            max_crop_bytes=settings.roboflow_max_crop_bytes,
        )
    if not settings.gemini_enabled:
        return local
    client = HttpGeminiClient(
        api_key=settings.gemini_api_key,
        base_url=settings.gemini_api_base,
        timeout=settings.gemini_timeout_seconds,
    )
    return GeminiExtractionEngine(
        client,
        model=settings.gemini_model,
        engine_dir=settings.ai_engine_path,
        local_engine=local,
        fallback=settings.gemini_fallback_local,
    )


__all__ = [
    "ENGINE_VERSION_SUFFIX",
    "PROMPT_VERSION",
    "FieldCrop",
    "GeminiClientError",
    "GeminiExtractionEngine",
    "GeminiVisionClient",
    "HttpGeminiClient",
    "build_extraction_engine",
    "build_prompt",
    "parse_response_text",
]
