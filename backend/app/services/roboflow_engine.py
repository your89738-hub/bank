"""Optional Roboflow-hosted EasyOCR workflow (D53).

D53 extends the D52 bank-authorised exception to a second provider. It reuses the
provider-neutral crop/assembly path in `gemini_engine`: only per-field crops of the
locally aligned canonical template page are sent (never the whole scan), the local
engine remains the fallback, and every text suggestion still requires human
verification.

Roboflow workflow API shape used here (from the workspace integration snippet):

    POST https://serverless.roboflow.com/<workspace>/workflows/<workflow-id>
    Authorization: Bearer <key>
    {"inputs": {"image": {"type": "base64", "value": "<base64 image>"}}}

The exact output schema of a hosted workflow is not verifiable without a live key, so
`parse_roboflow_text` accepts the common text/confidence keys and the integration is
marked unverified in the decision record. The key is never put in a URL, log or error.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from app.services.engine import EngineFailure
from app.services.gemini_engine import FieldCrop, GeminiExtractionEngine

TEXT_KEYS = frozenset({"text", "recognized_text", "transcription", "ocr_text"})
CONFIDENCE_KEYS = ("confidence", "score")
DEFAULT_CONFIDENCE = 0.5


class RoboflowClientError(Exception):
    """The Roboflow request or response failed; details never contain the key."""


def parse_roboflow_text(payload: Any) -> tuple[str, float | None]:
    """Collect recognised text and mean confidence from a workflow response.

    Works without knowing the exact nesting: any object key named one of
    `TEXT_KEYS` contributes its string value, and a sibling `confidence`/`score`
    number contributes to the mean. Raises when no text is found.
    """
    if isinstance(payload, str):
        text = payload.strip()
        if not text:
            raise RoboflowClientError("Roboflow returned no recognised text")
        return text, None

    texts: list[str] = []
    scores: list[float] = []

    def visit(node: Any) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                lowered = str(key).lower()
                if lowered in TEXT_KEYS and isinstance(value, str) and value.strip():
                    texts.append(value.strip())
                    for score_key in CONFIDENCE_KEYS:
                        score = node.get(score_key)
                        if (
                            isinstance(score, (int, float))
                            and not isinstance(score, bool)
                            and 0.0 <= float(score) <= 1.0
                        ):
                            scores.append(float(score))
                            break
                else:
                    visit(value)
        elif isinstance(node, (list, tuple)):
            for item in node:
                visit(item)

    visit(payload)
    if not texts:
        raise RoboflowClientError("Roboflow returned no recognised text")
    confidence = round(sum(scores) / len(scores), 4) if scores else None
    return " ".join(texts), confidence


class HttpRoboflowClient:
    """Thin stdlib client for one workflow, one crop per request."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        workspace: str,
        workflow_id: str,
        timeout: float = 45.0,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._workspace = workspace.strip()
        self._workflow_id = workflow_id.strip()
        self._timeout = timeout

    def build_request(self, crop: FieldCrop) -> urllib.request.Request:
        if not self._api_key.strip():
            raise RoboflowClientError("Roboflow API key is not configured")
        if not self._workspace or not self._workflow_id:
            raise RoboflowClientError("Roboflow workspace/workflow is not configured")
        if not self._base_url.startswith("https://"):
            raise RoboflowClientError("Roboflow API base must use https")
        body = {
            "inputs": {
                "image": {
                    "type": "base64",
                    "value": base64.b64encode(crop.data).decode("ascii"),
                }
            }
        }
        return urllib.request.Request(
            f"{self._base_url}/{self._workspace}/workflows/{self._workflow_id}",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )

    def _read_crop(self, crop: FieldCrop) -> tuple[str, float | None]:
        request = self.build_request(crop)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise RoboflowClientError(
                f"Roboflow request failed (HTTP {exc.code})"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RoboflowClientError(
                f"Roboflow request failed ({type(exc).__name__})"
            ) from exc
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RoboflowClientError("Roboflow returned invalid JSON") from exc
        return parse_roboflow_text(payload)

    def read_fields(
        self, crops: Sequence[FieldCrop], *, model: str
    ) -> Mapping[str, Any]:
        # The workflow is fixed by configuration; `model` only labels the extraction.
        del model
        fields: dict[str, Any] = {}
        for crop in crops:
            text, confidence = self._read_crop(crop)
            fields[crop.field] = {
                "value": text,
                "confidence": DEFAULT_CONFIDENCE if confidence is None else confidence,
            }
        return {"fields": fields}


class RoboflowExtractionEngine(GeminiExtractionEngine):
    """Primary Roboflow EasyOCR reader with the local engine as fallback (D53).

    EasyOCR reads text, not check marks, so checkbox groups are not requested; digit,
    date and handwriting crops are normalised from raw OCR text before the shared
    contract checks.
    """

    provider = "roboflow"
    method = "roboflow_field_crops"
    engine_suffix = "+roboflow"
    prompt_version = "roboflow-easyocr-v1"
    supports_checkboxes = False

    def _read_client(self, crops: Sequence[FieldCrop]) -> Mapping[str, Any]:
        try:
            return self._client.read_fields(crops, model=self._model)
        except RoboflowClientError as exc:
            raise EngineFailure(
                f"Roboflow request failed ({type(exc).__name__})"
            ) from exc

    def _normalise_value(self, crop: FieldCrop, value: Any) -> Any:
        text = str(value).strip()
        if crop.kind == "handwriting":
            return text
        digits = "".join(ch for ch in text if ch.isdigit())
        if crop.kind in {"digit_cells", "nrc_digits"}:
            if crop.min_digits and len(digits) < crop.min_digits:
                return None
            if crop.max_digits and len(digits) > crop.max_digits:
                return None
            return digits or None
        if crop.kind == "integer_digits":
            return int(digits) if digits else None
        if crop.kind == "date_digits":
            if len(digits) != 8:
                return None
            try:
                return date(
                    int(digits[4:8]), int(digits[2:4]), int(digits[0:2])
                ).isoformat()
            except ValueError:
                return None
        if crop.kind == "checkbox_group":
            return text if text in crop.options else None
        return None


__all__ = [
    "DEFAULT_CONFIDENCE",
    "HttpRoboflowClient",
    "RoboflowClientError",
    "RoboflowExtractionEngine",
    "parse_roboflow_text",
]
