"""CSV that is safe to open in a spreadsheet.

A cell whose text begins with ``=``, ``+``, ``-``, ``@``, a tab or a carriage return is read by Excel, LibreOffice
and Google Sheets as a formula. Titles, names and audit details are typed by people, so a document called
``=HYPERLINK("https://…", "Open")`` would run as a formula in the audit trail a compliance officer opens. Such a
cell is written with a leading apostrophe, which spreadsheets show as plain text. Numbers, dates and other
non-text values are written as they are.
"""
from __future__ import annotations

import csv
from collections.abc import Iterable
from typing import Any

TRIGGERS = ("=", "+", "-", "@", "\t", "\r")


def cell(value: Any) -> Any:
    """``value`` made safe for a spreadsheet cell (only text can carry a formula)."""
    if isinstance(value, str) and value.startswith(TRIGGERS):
        return "'" + value
    return value


class SafeWriter:
    """``csv.writer`` with every cell passed through :func:`cell`."""

    def __init__(self, f, **kwargs: Any):
        self._w = csv.writer(f, **kwargs)

    def writerow(self, row: Iterable[Any]) -> Any:
        return self._w.writerow([cell(v) for v in row])

    def writerows(self, rows: Iterable[Iterable[Any]]) -> None:
        for row in rows:
            self.writerow(row)


def writer(f, **kwargs: Any) -> SafeWriter:
    return SafeWriter(f, **kwargs)
