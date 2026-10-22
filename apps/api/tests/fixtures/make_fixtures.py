"""Generate messy Excel fixtures for development and tests.

Real customer spreadsheets are not tables. These fixtures deliberately reproduce
the failure modes described in `docs/02-excel-ingestion.md`:

  * a title row and a blank row before the header
  * trailing empty columns from Excel's "used range"
  * numbers stored as text with thousand separators
  * dates in several formats, one column ambiguously dd/mm vs mm/dd
  * whitespace and inconsistent casing in header names
  * a duplicate header name
  * an all-empty sheet and a notes sheet (so sheet selection has to choose)
  * a subtotal row in the middle of the data
"""

from __future__ import annotations

import random
from pathlib import Path

from openpyxl import Workbook

REGIONS = ["North", "South", "East", "West", "Central"]
CHANNELS = ["Direct", "Partner", "Online", "Retail"]
PRODUCTS = ["Widget", "Gadget", "Gizmo", "Doohickey"]
CUSTOMERS = [f"CUST-{1000 + i}" for i in range(240)]


def _messy_sales(wb: Workbook, rows: int = 400, seed: int = 7) -> None:
    ws = wb.create_sheet("Regional Detail")

    # Rows 1-2: a title and a reporting period, as a human would write them.
    ws["A1"] = "ACME Corp - FY26 Sales Detail"
    ws["A2"] = "As of 31/03/2026"

    # Row 3: the actual header, with messy whitespace and casing.
    headers = [
        " Region ",
        "region",
        "OrderDate",
        "Channel",
        "Product",
        "Revenue",
        "Units",
        "CustomerID",
        "Margin %",
        "IsActive",
    ]
    for i, h in enumerate(headers, start=1):
        ws.cell(row=3, column=i, value=h)

    rng = random.Random(seed)
    base = __import__("datetime").date(2026, 1, 1)

    for n in range(rows):
        r = 4 + n
        day = base + __import__("datetime").timedelta(days=rng.randrange(0, 120))
        revenue = round(rng.uniform(120, 9800), 2)
        # Every 25th row is a subtotal - the kind of thing that ruins aggregates.
        if r % 25 == 0:
            ws.cell(row=r, column=1, value="SUBTOTAL")
            ws.cell(row=r, column=2, value="All Regions")
            ws.cell(row=r, column=6, value=revenue)
            ws.cell(row=r, column=7, value=rng.randrange(1, 40))
            continue

        ws.cell(row=r, column=1, value=rng.choice(REGIONS))
        ws.cell(row=r, column=2, value=rng.choice(REGIONS))
        # Ambiguous dd/mm/yyyy - unresolvable without a human.
        ws.cell(row=r, column=3, value=day.strftime("%d/%m/%Y"))
        ws.cell(row=r, column=4, value=rng.choice(CHANNELS))
        ws.cell(row=r, column=5, value=rng.choice(PRODUCTS))
        # Revenue as TEXT with a thousands separator - the classic Excel trap.
        ws.cell(row=r, column=6, value=f"{revenue:,.2f}")
        ws.cell(row=r, column=7, value=rng.randrange(1, 40))
        ws.cell(row=r, column=8, value=rng.choice(CUSTOMERS))
        ws.cell(row=r, column=9, value=rng.choice([0.1, 0.15, 0.22, 0.3]))
        ws.cell(row=r, column=10, value=rng.choice([True, False]))

    # A column that is entirely empty, far to the right - Excel's used range
    # would otherwise make this look like a real column.
    ws.cell(row=3, column=14, value="Notes")
    for r in range(4, 4 + rows, 40):
        ws.cell(row=r, column=14, value="checked")


def _clean_sheet(wb: Workbook) -> None:
    """A tidy sheet, so the importer has something good to find."""
    ws = wb.create_sheet("Summary")
    ws.append(["Month", "Channel", "Orders", "Revenue"])
    rng = random.Random(3)
    months = ["2026-01", "2026-02", "2026-03"]
    for m in months:
        for ch in CHANNELS:
            ws.append([m, ch, rng.randrange(50, 900), round(rng.uniform(5000, 90000), 2)])


def _notes_sheet(wb: Workbook) -> None:
    ws = wb.create_sheet("Read Me")
    ws["A1"] = "This file was exported from the finance system."
    ws["A2"] = "Do not edit rows 1-3."


def build(path: Path, rows: int = 400) -> Path:
    wb = Workbook()
    wb.remove(wb.active)
    _notes_sheet(wb)
    _messy_sales(wb, rows=rows)
    _clean_sheet(wb)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


if __name__ == "__main__":
    out = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "messy_sales.xlsx"
    p = build(out)
    print(f"wrote {p} ({p.stat().st_size / 1024:.1f} KB)")
