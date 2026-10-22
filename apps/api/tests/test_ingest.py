"""Ingest tests - the messy-fixture behaviours from docs/02-excel-ingestion.md."""

from __future__ import annotations

from app.services.ingest.detect import detect_region, normalize_key
from app.services.ingest.pipeline import ingest_workbook
from app.services.ingest.reader import is_empty, open_workbook
from app.services.ingest.typing import infer_column_type, parse_number


class TestNumberParsing:
    def test_thousands_separator_us(self):
        assert parse_number("9,295.34") == 9295.34

    def test_thousands_separator_european(self):
        assert parse_number("9.295,34") == 9295.34

    def test_accounting_negative(self):
        assert parse_number("(1,234.56)") == -1234.56

    def test_currency_prefix(self):
        assert parse_number("$1,234.56") == 1234.56

    def test_percent_suffix(self):
        assert parse_number("12.5%") == 0.125

    def test_trailing_minus(self):
        assert parse_number("1234-") == -1234.0

    def test_identifier_is_not_a_number(self):
        # "CUST-1149" must not become -1149.
        assert parse_number("CUST-1149") is None
        assert parse_number("Order-42") is None

    def test_plain_numbers(self):
        assert parse_number(42) == 42.0
        assert parse_number("42") == 42.0
        assert parse_number("-3.5") == -3.5

    def test_rejects_garbage(self):
        assert parse_number("") is None
        assert parse_number("abc") is None
        assert parse_number(None) is None


class TestHeaderDetection:
    def test_finds_header_below_title_rows(self, messy_workbook_path):
        workbook = open_workbook(messy_workbook_path)
        sheet = next(s for s in workbook.sheets if s.name == "Regional Detail")
        region = detect_region(sheet)
        # The header is on row 3: a title, a date, then the header.
        assert region.header_row == 3
        assert region.header_values[0] == "Region"

    def test_finds_header_on_first_row(self, messy_workbook_path):
        workbook = open_workbook(messy_workbook_path)
        sheet = next(s for s in workbook.sheets if s.name == "Summary")
        region = detect_region(sheet)
        assert region.header_row == 1
        assert region.header_values[0] == "Month"

    def test_drops_phantom_columns(self, messy_workbook_path):
        workbook = open_workbook(messy_workbook_path)
        sheet = next(s for s in workbook.sheets if s.name == "Regional Detail")
        region = detect_region(sheet)
        names = region.header_values
        # K, L and M are entirely empty - Excel's "used range" artefacts.
        assert "Column 11" not in names
        assert "Column 12" not in names
        assert "Column 13" not in names
        assert "Notes" in names


class TestNormalizeKey:
    def test_strips_and_lowercases(self):
        assert normalize_key("  Revenue  ") == "revenue"

    def test_collapses_whitespace(self):
        assert normalize_key("Total   Revenue") == "total_revenue"

    def test_drops_punctuation(self):
        assert normalize_key("Order-Date") == "orderdate"

    def test_keeps_digits(self):
        assert normalize_key("Q1 Sales") == "q1_sales"


class TestTypeInference:
    def test_numeric_text_column_is_a_measure(self):
        ctype = infer_column_type("Revenue", ["1,234.50", "2,000.00", "10.25"])
        assert ctype.data_type == "float"
        assert ctype.semantic_role == "measure"

    def test_identifier_column_is_not_numeric(self):
        ctype = infer_column_type("CustomerID", ["CUST-1", "CUST-2", "CUST-3"])
        assert ctype.data_type == "string"
        assert ctype.semantic_role == "identifier"

    def test_boolean_column(self):
        ctype = infer_column_type("IsActive", ["TRUE", "FALSE", "TRUE", "TRUE"])
        assert ctype.data_type == "boolean"
        assert ctype.semantic_role == "boolean"

    def test_date_column(self):
        ctype = infer_column_type("OrderDate", ["2026-01-05", "2026-02-11", "2026-03-01"])
        assert ctype.data_type == "date"
        assert ctype.semantic_role == "temporal"

    def test_mostly_text_stays_text(self):
        ctype = infer_column_type("Notes", ["alpha", "beta", "gamma", "delta"])
        assert ctype.data_type == "string"
        assert ctype.semantic_role == "dimension"

    def test_unit_is_read_from_the_name(self):
        ctype = infer_column_type("Margin %", ["0.1", "0.2"])
        assert ctype.unit == "%"


class TestIngestResult:
    def test_produces_two_data_sheets(self, messy_ingest):
        result, _ = messy_ingest
        # "Read Me" is prose, not a data sheet.
        assert [s.name for s in result.sheets] == ["Regional Detail", "Summary"]

    def test_column_roles_are_correct(self, messy_ingest):
        result, _ = messy_ingest
        sheet = next(s for s in result.sheets if s.name == "Regional Detail")
        roles = {c.key: c.semantic_role for c in sheet.columns}
        assert roles["region"] == "dimension"
        assert roles["orderdate"] == "temporal"
        assert roles["revenue"] == "measure"
        assert roles["units"] == "measure"
        assert roles["customerid"] == "identifier"
        assert roles["margin"] == "measure"
        assert roles["isactive"] == "boolean"

    def test_duplicate_headers_get_distinct_keys(self, messy_ingest):
        result, _ = messy_ingest
        sheet = next(s for s in result.sheets if s.name == "Regional Detail")
        keys = [c.key for c in sheet.columns]
        assert "region" in keys
        assert "region_2" in keys
        assert len(keys) == len(set(keys))

    def test_subtotal_rows_are_present_but_worth_noting(self, messy_ingest):
        # Subtotals are the user's problem to handle, not ours to silently drop.
        result, _ = messy_ingest
        sheet = next(s for s in result.sheets if s.name == "Regional Detail")
        assert sheet.row_count > 380

    def test_parquet_written(self, messy_ingest):
        result, tmp = messy_ingest
        sheet = result.sheets[0]
        files = list((tmp / f"sheet_{sheet.ordinal}").glob("*.parquet"))
        assert files

    def test_empty_sheet_is_skipped(self, tmp_path):
        import openpyxl

        wb = openpyxl.Workbook()
        wb.active["A1"] = "Just a note"
        path = tmp_path / "note.xlsx"
        wb.save(path)
        try:
            ingest_workbook(path, tmp_path / "out")
        except Exception as exc:
            assert getattr(exc, "code", "") == "NO_DATA_ROWS"


class TestIsEmpty:
    def test_blank_values(self):
        assert is_empty(None)
        assert is_empty("")
        assert is_empty("   ")
        assert is_empty("\xa0")

    def test_excel_errors_are_empty(self):
        assert is_empty("#DIV/0!")
        assert is_empty("#N/A")

    def test_real_values_are_not_empty(self):
        assert not is_empty("0")
        assert not is_empty(0)
        assert not is_empty(False)
