"""Exports a person opens in a spreadsheet never carry a formula from text people or the model wrote (plan 38, R8.1)."""
from __future__ import annotations

import csv
import io

from openpyxl import load_workbook

from app import csv_safe
from app.tabular.export import workbook

NASTY = ['=HYPERLINK("https://evil.example","Open")', "+1+1", "-2+3", "@SUM(A1)", "\t=1", "\r=1"]


def test_cell_escapes_every_formula_start_and_leaves_the_rest():
    for v in NASTY:
        assert csv_safe.cell(v) == "'" + v
    for v in ["Board minutes", "", "a=b", "2026-11-04", None]:
        assert csv_safe.cell(v) == v
    assert csv_safe.cell(-5) == -5          # a number is not text: no formula possible


def test_safe_writer_round_trip():
    buf = io.StringIO()
    w = csv_safe.writer(buf)
    w.writerow(["Title", "Count"])
    w.writerows([[v, 1] for v in NASTY])
    rows = list(csv.reader(io.StringIO(buf.getvalue())))
    assert all(r[0].startswith("'") for r in rows[1:])
    assert rows[1][0] == "'" + NASTY[0]


def test_wall_report_csv_escapes_names():
    from app.access.walls import report_csv

    out = report_csv({"people": [{"name": "=cmd|' /C calc'!A0", "member_id": "m", "role": "", "actions": 1, "views": 0,
                                  "downloads": 0, "changes": 0, "denied": 0, "documents": 0, "first_at": "", "last_at": ""}],
                      "denied": []})
    assert "\n'=cmd" in out.replace("\r\n", "\n")


def test_review_workbook_has_no_formula_cells():
    view = {"group_by": "document", "columns": [{"column_id": "c1", "label": "=Party"}],
            "rows": [{"row_id": "r1", "restricted": False, "title": "=HYPERLINK(\"x\")", "folder_path": None, "document_id": "D1"}],
            "cells": [{"row_id": "r1", "column_id": "c1", "status": "done", "answer": "=1+1",
                       "citations": [{"document_id": "D1", "page": 1, "quote": "=evil()", "verified": True}]}]}
    wb = load_workbook(io.BytesIO(workbook(view)))
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                assert c.data_type != "f", (ws.title, c.coordinate, c.value)
    assert wb["Review"]["C2"].value == "=1+1"   # shown as the text it is
