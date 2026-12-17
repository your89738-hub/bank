"""Dependency-free Excel (XLSX) and PDF writers for reports (A3, Phase 10, D43).

The deployment does not need `openpyxl` or `reportlab`: XLSX is a small Open XML zip and
PDF is a minimal PDF 1.4 document using built-in Helvetica. PDF text is limited to
Latin-1; non-Latin characters in names are replaced with `?` (the XLSX export keeps them).
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import UTC
from xml.sax.saxutils import escape

from app.services.report_models import ReportResult, ReportSection, Scalar

_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_INVALID_SHEET = re.compile(r"[\[\]:*?/\\]")


def export_filename(report: ReportResult, fmt: str) -> str:
    return f"openflow-{report.kind.value}-{report.start_date}-{report.end_date}.{fmt}"


def _xml_text(value: Scalar) -> str:
    if value is None:
        return ""
    return _ILLEGAL_XML.sub("", str(value))


def _col_letter(index: int) -> str:
    letters = ""
    current = index + 1
    while current:
        current, remainder = divmod(current - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _cell_xml(reference: str, value: Scalar, style: int = 0) -> str:
    style_attr = f' s="{style}"' if style else ""
    if value is None or value == "":
        return f'<c r="{reference}"{style_attr}/>'
    if isinstance(value, bool):
        display = "Yes" if value else "No"
        return (
            f'<c r="{reference}" t="inlineStr"{style_attr}>'
            f"<is><t>{escape(display)}</t></is></c>"
        )
    if isinstance(value, (int, float)):
        return f'<c r="{reference}"{style_attr}><v>{value}</v></c>'
    text = escape(_xml_text(value))
    return (
        f'<c r="{reference}" t="inlineStr"{style_attr}>'
        f'<is><t xml:space="preserve">{text}</t></is></c>'
    )


def _row_xml(row_number: int, values: list[Scalar], style: int = 0) -> str:
    cells = "".join(
        _cell_xml(f"{_col_letter(index)}{row_number}", value, style)
        for index, value in enumerate(values)
    )
    return f'<row r="{row_number}">{cells}</row>'


def _sheet_xml(rows: list[tuple[list[Scalar], int]]) -> str:
    body = "".join(
        _row_xml(index, values, style)
        for index, (values, style) in enumerate(rows, start=1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>"
        f"{body}"
        "</sheetData></worksheet>"
    )


def _summary_rows(report: ReportResult) -> list[tuple[list[Scalar], int]]:
    generated = report.generated_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    rows: list[tuple[list[Scalar], int]] = [
        ([report.title], 1),
        ([f"Period: {report.period_label}"], 0),
        ([f"Dates: {report.start_date} to {report.end_date}"], 0),
        ([f"Generated: {generated}"], 0),
        ([], 0),
        (["Metric", "Value", "Hint"], 2),
    ]
    for metric in report.summary:
        rows.append(([metric.label, metric.value, metric.hint], 0))
    if report.notes:
        rows.append(([], 0))
        rows.append((["Notes"], 2))
        for note in report.notes:
            rows.append(([note], 0))
    return rows


def _section_rows(section: ReportSection) -> list[tuple[list[Scalar], int]]:
    rows: list[tuple[list[Scalar], int]] = [([section.title], 1)]
    headers = [column.label for column in section.columns]
    rows.append((headers, 2))
    for row in section.rows:
        rows.append(([_cell_value(row.get(column.key)) for column in section.columns], 0))
    if section.totals:
        rows.append(
            ([_cell_value(section.totals.get(column.key)) for column in section.columns], 1)
        )
    return rows


def _cell_value(value: Scalar) -> Scalar:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return value


def to_xlsx(report: ReportResult) -> bytes:
    """Render the report as a valid multi-sheet XLSX workbook."""
    sheets: list[tuple[str, list[tuple[list[Scalar], int]]]] = [
        ("Summary", _summary_rows(report))
    ]
    used_names = {"summary"}
    for section in report.sections:
        base = _INVALID_SHEET.sub(" ", section.title).strip()[:28] or "Section"
        name = base
        counter = 2
        while name.lower() in used_names:
            name = f"{base[:25]} {counter}"
            counter += 1
        used_names.add(name.lower())
        sheets.append((name, _section_rows(section)))

    content_types = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
    ]
    workbook_sheets = []
    workbook_rels = []
    for index, (name, _rows) in enumerate(sheets, start=1):
        content_types.append(
            f'<Override PartName="/xl/worksheets/sheet{index}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        workbook_sheets.append(
            f'<sheet name="{escape(name, {chr(34): "&quot;"})}" sheetId="{index}" '
            f'r:id="rId{index}"/>'
        )
        workbook_rels.append(
            f'<Relationship Id="rId{index}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{index}.xml"/>'
        )
    workbook_rels.append(
        f'<Relationship Id="rId{len(sheets) + 1}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
    )
    content_types.append("</Types>")

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{''.join(workbook_sheets)}</sheets></workbook>"
    )
    workbook_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{''.join(workbook_rels)}</Relationships>"
    )
    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="3"><fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFDCE9F7"/>'
        '<bgColor indexed="64"/></patternFill></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="3">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0"/>'
        "</cellXfs></styleSheet>"
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "".join(content_types))
        archive.writestr("_rels/.rels", root_rels_xml)
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
        archive.writestr("xl/styles.xml", styles_xml)
        for index, (_name, rows) in enumerate(sheets, start=1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", _sheet_xml(rows))
    return buffer.getvalue()


# --- PDF -----------------------------------------------------------------------------


def _pdf_text(value: Scalar, max_chars: int | None = None) -> str:
    text = "" if value is None else str(value)
    text = (" ".join(text.split())) if "\n" in text or "\r" in text else text
    if max_chars is not None and len(text) > max_chars:
        text = text[: max(1, max_chars - 3)] + "..."
    safe = text.encode("latin-1", "replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap(text: str, width: int) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if len(candidate) <= width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


class _PdfLayout:
    WIDTH = 842.0
    HEIGHT = 595.0
    MARGIN = 34.0
    TOP = 561.0
    BOTTOM = 34.0

    def __init__(self, report: ReportResult) -> None:
        self.report = report
        self.pages: list[list[str]] = []
        self.current: list[str] = []
        self.y = self.TOP
        self._new_page()

    def _new_page(self) -> None:
        if self.current:
            self.pages.append(self.current)
        self.current = []
        self.y = self.TOP
        header = _pdf_text(f"{self.report.title} - {self.report.period_label}", 120)
        self.current.append(self._text_cmd(header, 8, "F1", self.MARGIN, self.y))
        self.y -= 14

    def _text_cmd(self, text: str, size: float, font: str, x: float, y: float) -> str:
        escaped = _pdf_text(text)
        return f"BT /{font} {size:.1f} Tf {x:.1f} {y:.1f} Td ({escaped}) Tj ET"

    def _ensure(self, needed: float) -> None:
        if self.y - needed < self.BOTTOM:
            self._new_page()

    def line(self, text: str, *, size: float = 9, bold: bool = False) -> None:
        self._ensure(size + 4)
        font = "F2" if bold else "F1"
        self.current.append(
            self._text_cmd(_pdf_text(text, 190), size, font, self.MARGIN, self.y)
        )
        self.y -= size + 4

    def wrapped(self, text: str, *, size: float = 8) -> None:
        for part in _wrap(text, 150):
            self.line(part, size=size)

    def gap(self, amount: float = 6) -> None:
        self.y -= amount

    def table(self, section: ReportSection) -> None:
        self.line(section.title, size=11, bold=True)
        columns = section.columns
        if not columns:
            return
        available = self.WIDTH - 2 * self.MARGIN
        weights: list[int] = []
        sample_rows = section.rows[:200]
        for column in columns:
            lengths = [len(column.label)]
            for row in sample_rows:
                lengths.append(len(_cell_text(row.get(column.key))))
            if section.totals:
                lengths.append(len(_cell_text(section.totals.get(column.key))))
            weights.append(min(max(max(lengths), 4), 42))
        total = sum(weights)
        widths = [available * weight / total for weight in weights]
        font_size = 7.2 if len(columns) > 7 else 8.0

        def render_row(values: list[Scalar], *, bold: bool = False) -> None:
            self._ensure(font_size + 4)
            font = "F2" if bold else "F1"
            x = self.MARGIN
            for index, column in enumerate(columns):
                width = widths[index]
                capacity = max(2, int(width / (font_size * 0.52)))
                text = _pdf_text(_cell_value(values[index]), capacity)
                if column.align == "right":
                    x_pos = x + width - min(width, len(text) * font_size * 0.52) - 2
                else:
                    x_pos = x
                self.current.append(
                    self._text_cmd(
                        _pdf_text(_cell_value(values[index]), capacity),
                        font_size,
                        font,
                        max(x, x_pos),
                        self.y,
                    )
                )
                x += width
            self.y -= font_size + 4

        render_row([column.label for column in columns], bold=True)
        if not section.rows:
            self.line("No data in this period.", size=7.5)
        for row in section.rows:
            render_row([row.get(column.key) for column in columns])
            if len(self.current) > 400:
                self._new_page()
        if section.totals:
            render_row(
                [section.totals.get(column.key) for column in columns], bold=True
            )
        self.gap(6)

    def finish(self) -> list[list[str]]:
        if self.current:
            self.pages.append(self.current)
            self.current = []
        return self.pages


def _cell_text(value: Scalar) -> str:
    if value is None:
        return ""
    return str(value)


def to_pdf(report: ReportResult) -> bytes:
    """Render a landscape A4 PDF with built-in Helvetica."""
    layout = _PdfLayout(report)
    layout.line(report.title, size=15, bold=True)
    layout.line(f"Period: {report.period_label}", size=9)
    layout.line(f"Dates: {report.start_date} to {report.end_date}", size=8)
    generated = report.generated_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    layout.line(f"Generated: {generated}", size=8)
    layout.gap(6)
    layout.line("Summary", size=11, bold=True)
    for metric in report.summary:
        hint = f" ({metric.hint})" if metric.hint else ""
        layout.line(f"{metric.label}: {metric.value}{hint}", size=9)
    layout.gap(8)
    for section in report.sections:
        layout.table(section)
    if report.notes:
        layout.line("Notes", size=10, bold=True)
        for note in report.notes:
            layout.wrapped(f"- {note}", size=7.5)
    pages = layout.finish()

    # Object plan: 1 = catalog, 2 = pages, 3 = regular font, 4 = bold font,
    # then each page is followed by its content stream (5/6, 7/8, ...).
    pages_id = 2
    regular_id = 3
    bold_id = 4
    objects: list[bytes] = [
        b"",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
    ]
    page_ids: list[int] = []
    for commands in pages:
        content = "\n".join(commands).encode("latin-1", "replace")
        page_id = len(objects) + 1
        content_id = page_id + 1
        page_ids.append(page_id)
        objects.append(
            (
                f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 "
                f"{int(layout.WIDTH)} {int(layout.HEIGHT)}] "
                f"/Resources << /Font << /F1 {regular_id} 0 R /F2 {bold_id} 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("ascii")
        )
        objects.append(
            f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
            + content
            + b"\nendstream"
        )
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[0] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    objects[1] = (
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    )

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode("ascii"))
        output.extend(body)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(output)


__all__ = ["export_filename", "to_pdf", "to_xlsx"]
