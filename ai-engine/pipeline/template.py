"""Loader and validator for the single form template (D27, D48).

The template JSON is the source of truth for the canonical page size and every field
box. The engine never hard-codes coordinates; calibrating the provisional layout to the
bank's real printed form only means shipping a new template file and version string.

`template_mcb_v2.json` (the real M CB form pages, D48) is the default template;
`template_v1.json` remains the provisional layout for legacy synthetic fixtures.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from PIL import Image

PROVISIONAL_TEMPLATE_PATH = (
    Path(__file__).resolve().parent.parent / "models" / "template_v1.json"
)
DEFAULT_TEMPLATE_PATH = (
    Path(__file__).resolve().parent.parent / "models" / "template_mcb_v2.json"
)
PROVISIONAL_TEMPLATE_VERSION = "v1-provisional"

ALLOWED_FIELD_KINDS = {
    "manual",
    "digit_cells",
    "date_digits",
    "integer_digits",
    "checkbox_group",
}


class TemplateError(ValueError):
    """Raised when a template file is missing data or self-inconsistent."""


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    width: int
    height: int

    @property
    def x2(self) -> int:
        return self.x + self.width

    @property
    def y2(self) -> int:
        return self.y + self.height

    def as_dict(self) -> dict[str, int]:
        return {"x": self.x, "y": self.y, "width": self.width, "height": self.height}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Box:
        try:
            box = cls(
                x=int(raw["x"]),
                y=int(raw["y"]),
                width=int(raw["width"]),
                height=int(raw["height"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise TemplateError(f"invalid box definition: {raw!r}") from exc
        if box.width <= 0 or box.height <= 0 or box.x < 0 or box.y < 0:
            raise TemplateError(f"box has non-positive size or negative origin: {box}")
        return box


@dataclass(frozen=True)
class FieldDef:
    name: str
    kind: str
    label: str
    box: Box | None = None
    cells: tuple[Box, ...] = ()
    options: tuple[tuple[str, Box], ...] = ()
    min_digits: int = 0
    max_digits: int = 0
    date_format: str | None = None


@dataclass(frozen=True)
class FormTemplate:
    template_id: str
    version: str
    width: int
    height: int
    page_frame: Box
    fields: dict[str, FieldDef]
    source_path: Path | None = None
    reference_image: Path | None = None

    def field(self, name: str) -> FieldDef:
        try:
            return self.fields[name]
        except KeyError as exc:
            raise TemplateError(f"template is missing field '{name}'") from exc


def _parse_digit_cells(name: str, raw: dict[str, Any]) -> FieldDef:
    cells_raw = raw.get("cells")
    if not isinstance(cells_raw, list) or not cells_raw:
        raise TemplateError(f"field '{name}' needs a non-empty cells list")
    cells = tuple(Box.from_dict(cell) for cell in cells_raw)
    min_digits = int(raw.get("min_digits", 0))
    max_digits = int(raw.get("max_digits", len(cells)))
    if min_digits < 0 or max_digits < min_digits or max_digits > len(cells):
        raise TemplateError(f"field '{name}' has inconsistent digit bounds")
    return FieldDef(
        name=name,
        kind=str(raw["kind"]),
        label=str(raw.get("label", name)),
        cells=cells,
        min_digits=min_digits,
        max_digits=max_digits,
        date_format=str(raw["format"]) if raw.get("format") else None,
    )


def parse_template(data: dict[str, Any], *, source_path: Path | None = None) -> FormTemplate:
    try:
        template_id = str(data["template_id"])
        version = str(data["version"])
        size = data["canonical_size"]
        width = int(size["width"])
        height = int(size["height"])
        page_frame = Box.from_dict(data["page_frame"])
        fields_raw = data["fields"]
    except (KeyError, TypeError, ValueError) as exc:
        raise TemplateError(f"template is missing required keys: {exc}") from exc
    if width < 200 or height < 200:
        raise TemplateError("canonical size is too small")
    if not isinstance(fields_raw, dict) or not fields_raw:
        raise TemplateError("template has no fields")
    if (
        page_frame.x < 0
        or page_frame.y < 0
        or page_frame.x2 > width
        or page_frame.y2 > height
    ):
        raise TemplateError("page_frame lies outside the canonical page")

    def inside_page(box: Box, where: str) -> None:
        if box.x < 0 or box.y < 0 or box.x2 > width or box.y2 > height:
            raise TemplateError(f"{where} lies outside the canonical page: {box}")

    inside_page(page_frame, "page_frame")
    fields: dict[str, FieldDef] = {}
    for name, raw in fields_raw.items():
        if not isinstance(raw, dict):
            raise TemplateError(f"field '{name}' must be an object")
        kind = str(raw.get("kind", ""))
        if kind not in ALLOWED_FIELD_KINDS:
            raise TemplateError(f"field '{name}' has unknown kind '{kind}'")
        if kind == "manual":
            box = Box.from_dict(raw["box"])
            inside_page(box, f"field '{name}'")
            field = FieldDef(
                name=name,
                kind=kind,
                label=str(raw.get("label", name)),
                box=box,
            )
        elif kind in {"digit_cells", "date_digits", "integer_digits"}:
            field = _parse_digit_cells(name, raw)
            if kind == "date_digits" and len(field.cells) != 8:
                raise TemplateError(f"field '{name}' must define 8 date cells")
            for index, cell in enumerate(field.cells):
                inside_page(cell, f"field '{name}' cell {index}")
        else:
            options_raw = raw.get("options")
            if not isinstance(options_raw, list) or len(options_raw) < 2:
                raise TemplateError(f"field '{name}' needs at least two checkbox options")
            options: list[tuple[str, Box]] = []
            for option in options_raw:
                try:
                    value = str(option["value"])
                    box = Box.from_dict(option["box"])
                except (KeyError, TypeError, ValueError) as exc:
                    raise TemplateError(f"field '{name}' has invalid option") from exc
                inside_page(box, f"field '{name}' option '{value}'")
                options.append((value, box))
            if len({value for value, _ in options}) != len(options):
                raise TemplateError(f"field '{name}' has duplicate option values")
            field = FieldDef(
                name=name,
                kind=kind,
                label=str(raw.get("label", name)),
                options=tuple(options),
            )
        fields[name] = field

    reference_raw = data.get("reference_image")
    if reference_raw is not None and (
        not isinstance(reference_raw, str) or not reference_raw.strip()
    ):
        raise TemplateError("reference_image must be a non-empty file name")

    return FormTemplate(
        template_id=template_id,
        version=version,
        width=width,
        height=height,
        page_frame=page_frame,
        fields=fields,
        source_path=source_path,
        reference_image=Path(reference_raw) if reference_raw is not None else None,
    )


def _resolve_reference_image(template: FormTemplate, source: Path) -> Path:
    if template.reference_image is None:
        raise TemplateError("template must define reference_image for orientation checks")
    reference = template.reference_image
    if not reference.is_absolute():
        reference = source.parent / reference
    reference = reference.resolve()
    if not reference.is_file():
        raise TemplateError(f"template reference_image not found: {reference}")
    try:
        with Image.open(reference) as image:
            image.load()
            size = image.size
    except (OSError, ValueError) as exc:
        raise TemplateError(f"template reference_image cannot be decoded: {exc}") from exc
    if size != (template.width, template.height):
        raise TemplateError(
            "template reference_image must match canonical_size "
            f"({template.width}x{template.height}), got {size[0]}x{size[1]}"
        )
    return reference


def load_template(path: str | Path | None = None) -> FormTemplate:
    source = Path(path) if path is not None else DEFAULT_TEMPLATE_PATH
    if not source.is_file():
        raise TemplateError(f"template file not found: {source}")
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TemplateError(f"cannot read template {source}: {exc}") from exc
    if not isinstance(data, dict):
        raise TemplateError("template root must be a JSON object")
    template = parse_template(data, source_path=source)
    return replace(template, reference_image=_resolve_reference_image(template, source))
