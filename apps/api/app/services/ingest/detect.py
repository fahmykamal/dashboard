"""Header and data-region detection.

The header is often not on row 1. Real files have a title, a blank line, a
reporting period, and then the header. This module finds it, and is written so
that the *guess is always shown to the user* - the wizard lets them click any
other row. Detecting well and letting the user correct are both required; the
first buys speed, the second buys correctness.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.services.ingest.reader import SheetData, is_empty

# A header label is text that is not a number and not a date.
_NUMERIC_RE = re.compile(r"^[\s$€£¥]*[-+]?[\d,.]+%?\s*$")
_DATEISH_RE = re.compile(r"^\s*\d{1,4}[-/]\d{1,2}[-/]\d{1,4}\s*$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


@dataclass
class Region:
    """The detected shape of a sheet."""

    header_row: int  # 1-based
    data_start_row: int  # 1-based
    last_column: int  # 0-based index of the last meaningful column
    header_values: list[str]
    data_rows: list[list]
    skipped_empty_rows: int
    candidate_scores: list[tuple[int, float]]  # (row_number_1_based, score)


def clean_header(value: object) -> str:
    """Normalise a header cell into a display name."""
    if value is None:
        return ""
    text = _CONTROL_RE.sub(" ", str(value))
    text = text.replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def normalize_key(name: str) -> str:
    """Stable identity key for a column (docs/01-data-model.md section 4)."""
    text = clean_header(name).lower()
    text = re.sub(r"[^\w\s]", "", text)
    return re.sub(r"\s+", "_", text).strip("_")


def _row_values(sheet: SheetData, row_index: int) -> list:
    return sheet.rows[row_index] if row_index < len(sheet.rows) else []


def _row_density(values: list) -> int:
    return sum(1 for v in values if not is_empty(v))


def _looks_like_header(values: list) -> tuple[int, int]:
    """Return (non_empty, text_like) counts for a candidate header row."""
    non_empty = 0
    text_like = 0
    for v in values:
        if is_empty(v):
            continue
        non_empty += 1
        if isinstance(v, str):
            s = v.strip()
            if s and not _NUMERIC_RE.match(s) and not _DATEISH_RE.match(s):
                text_like += 1
    return non_empty, text_like


def score_header_row(sheet: SheetData, row_index: int, max_scan: int = 60) -> float:
    """Score how likely a row is to be the header. Higher is better."""
    values = _row_values(sheet, row_index)
    non_empty, text_like = _looks_like_header(values)
    if non_empty == 0:
        return 0.0

    # Uniqueness of the labels - repeated values are rarely headers.
    labels = [str(v).strip().lower() for v in values if not is_empty(v)]
    unique_ratio = len(set(labels)) / len(labels) if labels else 0.0

    # Data usually follows the header.
    below = _row_values(sheet, row_index + 1)
    below_density = _row_density(below) / max(non_empty, 1) if below else 0.0

    # A title row is usually a single long string; penalise lone values.
    spread = 0.4 if non_empty <= 2 else 1.0

    score = (
        0.45 * (text_like / non_empty)
        + 0.20 * unique_ratio
        + 0.25 * min(below_density, 1.0)
        + 0.10 * spread
    )

    # A row of pure numbers is almost never a header.
    if text_like == 0:
        score *= 0.15
    return round(score, 4)


def detect_header_row(sheet: SheetData, max_scan: int = 60) -> tuple[int, list[tuple[int, float]]]:
    """Return the best header row index (0-based) and the scored candidates."""
    limit = min(max_scan, sheet.height)
    candidates: list[tuple[int, float]] = []
    for r in range(limit):
        s = score_header_row(sheet, r)
        if s > 0:
            candidates.append((r + 1, s))  # 1-based for display
    if not candidates:
        return 0, []

    candidates.sort(key=lambda t: (-t[1], t[0]))
    best_row = candidates[0][0]  # 1-based
    row_index = best_row - 1  # convert to 0-based index
    # Walk forward past blank rows directly beneath the header.
    while row_index + 1 < sheet.height and _row_density(_row_values(sheet, row_index + 1)) == 0:
        row_index += 1
    return row_index, candidates


def detect_region(sheet: SheetData, header_row_index: int | None = None) -> Region:
    """Find the header row, the data extent, and the rows that follow."""
    if header_row_index is None:
        header_row_index, candidates = detect_header_row(sheet)
    else:
        candidates = [(header_row_index + 1, score_header_row(sheet, header_row_index))]

    header_values_raw = _row_values(sheet, header_row_index)
    header_values = [clean_header(v) for v in header_values_raw]

    # Which columns are real? A column is kept if it has a header OR any data.
    # Columns with neither are Excel's phantom "used range" columns.
    grid_width = max((len(r) for r in sheet.rows), default=0)
    kept: list[int] = []
    for i in range(grid_width):
        has_header = i < len(header_values) and bool(header_values[i])
        has_data = any(
            i < len(row) and not is_empty(row[i])
            for row in sheet.rows[header_row_index + 1 :]
        )
        if has_header or has_data:
            kept.append(i)

    # `last_column` is the width of the trimmed grid, minus one. `kept` may
    # skip interior phantom columns, so the grid is re-indexed onto them.
    last_column = len(kept) - 1
    if last_column < 0:
        # No usable header and no data: fall back to the raw extent.
        last_column = grid_width - 1
        kept = list(range(last_column + 1))

    data_rows: list[list] = []
    skipped_empty = 0
    for r in range(header_row_index + 1, sheet.height):
        values = _row_values(sheet, r)
        trimmed = [values[i] if i < len(values) else None for i in kept]
        if _row_density(trimmed) == 0:
            skipped_empty += 1
            continue
        data_rows.append(trimmed)

    # Re-index the header onto the kept columns.
    header_values = [
        header_values[i] if i < len(header_values) else "" for i in kept
    ]

    # A header cell that is blank but has data beneath it still needs a name.
    seen: dict[str, int] = {}
    for i in range(min(len(header_values), last_column + 1)):
        if not header_values[i]:
            header_values[i] = f"Column {i + 1}"
        base = header_values[i]
        key = normalize_key(base)
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            header_values[i] = f"{base} #{seen[key]}"

    return Region(
        header_row=header_row_index + 1,
        data_start_row=header_row_index + 2,
        last_column=last_column,
        header_values=header_values,
        data_rows=data_rows,
        skipped_empty_rows=skipped_empty,
        candidate_scores=candidates[:8],
    )


def score_sheet(sheet: SheetData) -> float:
    """Rank sheets so the likely data tab can be surfaced first."""
    if sheet.height == 0:
        return 0.0

    region = detect_region(sheet)
    if not region.data_rows:
        return 0.0

    width = max(region.last_column + 1, 1)
    density = min(1.0, len(region.data_rows) / 50)

    # How many rows share the same non-empty column pattern (a tabular block).
    patterns = [
        tuple(bool(not is_empty(v)) for v in row) for row in region.data_rows[:200]
    ]
    if patterns:
        most_common = max(patterns.count(p) for p in set(patterns))
        tabularity = most_common / len(patterns)
    else:
        tabularity = 0.0

    numeric_cells = sum(
        1
        for row in region.data_rows[:200]
        for v in row
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    )
    total_cells = max(
        (sum(1 for v in row if not is_empty(v)) for row in region.data_rows[:200]),
        default=1,
    )
    purity = numeric_cells / total_cells

    return round(
        0.35 * density + 0.25 * tabularity + 0.20 * min(width / 12, 1.0) + 0.10 * purity + 0.10,
        4,
    )
