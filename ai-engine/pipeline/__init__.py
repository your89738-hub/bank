"""Structured field extraction pipeline (Phase 6).

Implements D18 (no handwriting model), D27 (single form template) and D28
(accuracy gate measured in Phase 1.5). The engine is local-only: it reads an image,
returns field values with per-field confidence and never writes to MongoDB or RPA.
"""

from pipeline.checkbox import CheckboxReading, read_checkbox_group
from pipeline.digits import DigitClassifier, DigitFieldReading, read_digit_field
from pipeline.extract import ENGINE_VERSION, ExtractionResult, extract_form
from pipeline.preprocess import (
    ImageDecodeError,
    PageDetection,
    PreprocessedPage,
    preprocess_image,
)
from pipeline.template import (
    Box,
    FieldDef,
    FormTemplate,
    TemplateError,
    load_template,
)

__all__ = [
    "ENGINE_VERSION",
    "Box",
    "CheckboxReading",
    "DigitClassifier",
    "DigitFieldReading",
    "ExtractionResult",
    "FieldDef",
    "FormTemplate",
    "ImageDecodeError",
    "PageDetection",
    "PreprocessedPage",
    "TemplateError",
    "extract_form",
    "load_template",
    "preprocess_image",
    "read_checkbox_group",
    "read_digit_field",
]
