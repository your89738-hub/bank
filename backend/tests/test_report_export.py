"""Dependency-free XLSX and PDF export validation (Phase 10, D43)."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import UTC, datetime
from xml.etree import ElementTree

from app.models.enums import ReportKind
from app.services.report_export import export_filename, to_pdf, to_xlsx
from app.services.report_models import (
    ReportColumn,
    ReportMetric,
    ReportResult,
    ReportSection,
)

XML_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def sample_report() -> ReportResult:
    return ReportResult(
        kind=ReportKind.DAILY_PROCESSING,
        title="Daily Processing Report",
        period_label="17 Dec 2026",
        start_date="2026-12-17",
        end_date="2026-12-17",
        generated_at=datetime(2026, 12, 17, 7, 0, tzinfo=UTC),
        summary=[
            ReportMetric(label="Forms uploaded", value=3, hint="created"),
            ReportMetric(label="Machine-field agreement", value="62.5%", hint=None),
        ],
        sections=[
            ReportSection(
                key="by_branch",
                title="Processing by branch",
                columns=[
                    ReportColumn(key="branch", label="Branch"),
                    ReportColumn(key="uploads", label="Forms uploaded", align="right"),
                ],
                rows=[
                    {"branch": "Meiktila", "uploads": 2},
                    {"branch": "မန္တလေး", "uploads": 1},
                    {"branch": None, "uploads": 0},
                ],
                totals={"branch": "Total", "uploads": 3},
            ),
            ReportSection(
                key="empty",
                title="Empty section",
                columns=[ReportColumn(key="label", label="Label")],
                rows=[],
            ),
        ],
        notes=["Activity is counted in Asia/Yangon (UTC+06:30)."],
    )


def test_export_filename_uses_kind_and_dates() -> None:
    report = sample_report()
    assert (
        export_filename(report, "xlsx")
        == "openflow-daily_processing-2026-12-17-2026-12-17.xlsx"
    )


def test_xlsx_is_a_valid_workbook_with_all_sheets_and_unicode() -> None:
    payload = to_xlsx(sample_report())

    assert payload[:2] == b"PK"
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = set(archive.namelist())
        assert {
            "[Content_Types].xml",
            "_rels/.rels",
            "xl/workbook.xml",
            "xl/_rels/workbook.xml.rels",
            "xl/styles.xml",
            "xl/worksheets/sheet1.xml",
            "xl/worksheets/sheet2.xml",
            "xl/worksheets/sheet3.xml",
        } <= names
        for name in names:
            if name.endswith((".xml", ".rels")):
                ElementTree.fromstring(archive.read(name))

        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        assert len(workbook.findall(f".//{XML_NS}sheet")) == 3

        sheet2 = archive.read("xl/worksheets/sheet2.xml").decode("utf-8")
        assert "Meiktila" in sheet2
        assert "မန္တလေး" in sheet2
        assert "Total" in sheet2
        assert "<v>3</v>" in sheet2  # numeric cell stays numeric


def test_pdf_is_valid_and_contains_title_and_pages() -> None:
    payload = to_pdf(sample_report())
    text = payload.decode("latin-1")

    assert payload.startswith(b"%PDF-1.4\n")
    assert text.rstrip().endswith("%%EOF")
    assert "Daily Processing Report" in text
    assert "17 Dec 2026" in text
    # Non-Latin glyphs cannot be represented in built-in Helvetica: replaced, not dropped.
    assert "?" in text and "မန္တလေး" not in text

    # Every xref entry must point at the matching "N 0 obj" line.
    assert "trailer" in text
    size = int(re.search(r"/Size (\d+)", text).group(1))  # type: ignore[union-attr]
    catalog_root = re.search(r"/Root (\d+) 0 R", text).group(1)  # type: ignore[union-attr]
    assert catalog_root == "1"
    xref_start = int(text.rsplit("startxref\n", 1)[1].split("\n", 1)[0])
    assert text[xref_start:].startswith("xref\n0 ")
    entries = re.findall(r"^(\d{10}) (\d{5}) ([nf]) $", text, re.MULTILINE)
    assert len(entries) == size
    assert entries[0] == ("0000000000", "65535", "f")
    for number, (offset, _gen, kind) in enumerate(entries[1:], start=1):
        assert kind == "n"
        start = int(offset)
        assert text[start:].startswith(f"{number} 0 obj\n")

    # Each page /Contents reference must point at a content stream object.
    page_objects = re.findall(
        r"(\d+) 0 obj\n<< /Type /Page .*?/Contents (\d+) 0 R >>", text, re.DOTALL
    )
    assert page_objects
    for page_id, contents_id in page_objects:
        stream_start = text.index(f"{contents_id} 0 obj\n")
        assert text[stream_start:].startswith(f"{contents_id} 0 obj\n<< /Length ")
        assert "/Parent 2 0 R" in text[text.index(f"{page_id} 0 obj\n"):]
