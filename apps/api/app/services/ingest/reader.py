"""Workbook reading.

Wraps `python_calamine` and normalises the differences between spreadsheet
formats. Everything above this module deals in plain Python values and never
touches a file format directly.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from python_calamine import CalamineError, CalamineWorkbook, PasswordError


class WorkbookError(Exception):
    """Raised when a workbook cannot be opened or read."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class SheetData:
    """One worksheet, materialised as a rectangular grid of Python values.

    `rows` includes every row from the sheet's used range, so `rows[0]` is the
    first row of the sheet and row indices are stable for header detection.
    """

    name: str
    ordinal: int
    rows: list[list[Any]] = field(default_factory=list)
    hidden: bool = False

    @property
    def height(self) -> int:
        return len(self.rows)

    @property
    def width(self) -> int:
        return max((len(r) for r in self.rows), default=0)

    def cell(self, row: int, col: int) -> Any:
        """Cell access that tolerates ragged rows."""
        if row >= len(self.rows):
            return None
        r = self.rows[row]
        if col >= len(r):
            return None
        return r[col]


@dataclass
class Workbook:
    path: Path
    sheets: list[SheetData]

    @property
    def sheet_names(self) -> list[str]:
        return [s.name for s in self.sheets]


def _detect_format(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm", ".xlsb", ".xltx", ".xltm"}:
        return "xlsx"
    if suffix in {".xls", ".xlt"}:
        return "xls"
    if suffix in {".ods", ".ots"}:
        return "ods"
    if suffix == ".csv":
        return "csv"
    return suffix.lstrip(".") or "unknown"


def open_workbook(path: Path) -> Workbook:
    """Open a workbook and materialise every sheet.

    Raises `WorkbookError` with a machine-readable code for the failures that
    matter to a user: a password-protected file, a corrupt zip, an unsupported
    format.
    """
    fmt = _detect_format(path)
    if fmt not in {"xlsx", "xls", "ods"}:
        raise WorkbookError("UNSUPPORTED_FORMAT", f"Unsupported file format: {path.suffix}")

    try:
        wb = CalamineWorkbook.from_path(str(path))
    except PasswordError as exc:
        raise WorkbookError(
            "PASSWORD_PROTECTED",
            "This file is password protected. Remove the password and upload it again.",
        ) from exc
    except CalamineError as exc:
        raise WorkbookError("PARSE_FAILED", f"Could not read the workbook: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - surface any parser failure cleanly
        raise WorkbookError("PARSE_FAILED", f"Could not read the workbook: {exc}") from exc

    sheets: list[SheetData] = []
    try:
        metadata = {m.name: m for m in wb.sheets_metadata}
        for ordinal, name in enumerate(wb.sheet_names):
            try:
                sheet = wb.get_sheet_by_name(name)
                # `skip_empty_area=False` keeps true cell coordinates so header
                # detection can talk about "row 3" honestly.
                rows = sheet.to_python(skip_empty_area=False)
            except Exception as exc:  # noqa: BLE001 - one bad sheet must not kill the file
                raise WorkbookError(
                    "PARSE_FAILED", f"Could not read sheet '{name}': {exc}"
                ) from exc

            meta = metadata.get(name)
            hidden = bool(getattr(meta, "hidden", False)) if meta is not None else False
            sheets.append(SheetData(name=name, ordinal=ordinal, rows=rows, hidden=hidden))
    finally:
        try:
            wb.close()
        except Exception:  # noqa: BLE001, S110 - closing must never mask the real error
            pass

    if not sheets:
        raise WorkbookError("EMPTY_FILE", "This workbook has no sheets.")

    return Workbook(path=path, sheets=sheets)


def is_empty(value: Any) -> bool:
    """True for cells that carry no information.

    Covers None, empty/whitespace-only strings, and Excel error values, which
    calamine surfaces as strings starting with '#'.
    """
    if value is None:
        return True
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return True
        if stripped.startswith("#") and stripped.endswith(("!", "?", "A")):
            # #DIV/0!, #N/A, #VALUE! - Excel error values, not real data.
            return True
    return False


def cell_type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, dt.datetime):
        return "datetime"
    if isinstance(value, dt.date):
        return "date"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "text"
    return "other"
