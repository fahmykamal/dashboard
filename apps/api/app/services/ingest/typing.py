"""Type and semantic-role inference.

Two jobs, and the second matters more than the first:

1. **Type** - is this column text, a number, a date? Numbers written as text
   ("9,295.34") and dates written as strings ("11/02/2026") are the two that
   matter in practice.
2. **Role** - is this column a *dimension* (groupable), a *measure* (aggregatable),
   a *temporal* (date axis), or an *identifier* (high-cardinality, not
   aggregatable)? The role is the vocabulary the whole product speaks. It is
   what makes "which charts can I use?" answerable without trial and error.

Inference is consensus-based: a type must win for a threshold of values, not
just the first one. Values that fail to parse are dropped rather than coerced.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

from app.services.ingest.detect import normalize_key
from app.services.ingest.reader import is_empty

# --- Number parsing -------------------------------------------------------

_CURRENCY = "$€£¥₹"
# After stripping currency, whitespace and signs, the remainder must still look
# like a number. Letters are NOT stripped - "CUST-1149" is an identifier, not
# the number -1149.
_NUMERIC_SHAPE = re.compile(
    r"^-?\d{1,3}(?:[,.]\d{3})+(?:[.,]\d+)?$"  # 1,234,567.89  /  1.234.567,89
    r"|^-?\d+[.,]\d+$"  # 1234.56  /  1234,56
    r"|^-?\d+$"  # 1234
)


def parse_number(value: Any) -> float | None:
    """Parse a cell into a number, or None if it is not one.

    Handles the traps: thousand separators in either convention, accounting
    parentheses for negatives, currency symbols, percent suffixes, and trailing
    signs. Anything containing letters is rejected rather than coerced.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return None

    text = value.strip().replace("\xa0", "").replace(" ", "")
    if not text:
        return None

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()

    percent = text.endswith("%")
    if percent:
        text = text[:-1].strip()

    for ch in _CURRENCY:
        text = text.replace(ch, "")

    # Trailing sign: "1,234-"
    if text.endswith("-"):
        negative = not negative
        text = text[:-1]
    elif text.endswith("+"):
        text = text[:-1]

    text = text.strip()
    if not text:
        return None

    # A minus sign anywhere but the front means this is not a number.
    if "-" in text[1:]:
        return None

    if not _NUMERIC_SHAPE.match(text):
        return None

    try:
        if re.match(r"^-?\d{1,3}(?:[,.]\d{3})+(?:[.,]\d+)?$", text):
            if "." in text and "," in text:
                # Whichever separator comes last is the decimal point.
                if text.rfind(".") > text.rfind(","):
                    text = text.replace(",", "")  # 1,234.56
                else:
                    text = text.replace(".", "").replace(",", ".")  # 1.234,56
            elif "." in text:
                text = text.replace(".", "")  # 1.234.567
            else:
                text = text.replace(",", "")  # 1,234,567
        elif "," in text and "." not in text:
            head, _, tail = text.rpartition(",")
            if len(tail) == 3 and tail.isdigit() and "," not in head:
                text = text.replace(",", "")  # 1,234
            else:
                text = text.replace(",", ".")  # 1,5
        number = float(text)
    except ValueError:
        return None

    if percent:
        number = number / 100.0
    return -number if negative else number


def parse_integer(value: Any) -> int | None:
    number = parse_number(value)
    if number is None:
        return None
    if abs(number - round(number)) > 1e-9:
        return None
    return int(round(number))


# --- Date parsing ---------------------------------------------------------

_DATE_FORMATS = [
    ("iso", "%Y-%m-%d"),
    ("iso", "%Y-%m-%dT%H:%M:%S"),
    ("iso", "%Y-%m-%d %H:%M:%S"),
    ("dmy", "%d/%m/%Y"),
    ("mdy", "%m/%d/%Y"),
    ("dmy", "%d-%m-%Y"),
    ("mdy", "%m-%d-%Y"),
    ("ymd", "%Y/%m/%d"),
    ("dmy", "%d.%m.%Y"),
    ("dmy", "%d %b %Y"),
    ("dmy", "%b %d, %Y"),
    ("dmy", "%d-%b-%Y"),
    ("dmy", "%d %B %Y"),
]

# Formats whose day/month order cannot be told apart without context.
_AMBIGUOUS = {"dmy", "mdy"}


def _parse_with_format(text: str, fmt: str) -> dt.date | None:
    try:
        parsed = dt.datetime.strptime(text, fmt).date()
    except ValueError:
        return None
    if parsed.year < 1900 or parsed.year > 2200:
        return None
    return parsed


def parse_date(value: Any) -> dt.date | None:
    """Best-effort parse of a single cell into a date."""
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    for _, fmt in _DATE_FORMATS:
        parsed = _parse_with_format(text, fmt)
        if parsed is not None:
            return parsed
    return None


def _first_components(text: str) -> tuple[int, int] | None:
    parts = re.split(r"[/\-.]", text.strip())
    if len(parts) != 3:
        return None
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return None


def is_ambiguous_date_text(value: Any) -> bool:
    """True when a date's day/month order cannot be determined from the text."""
    if not isinstance(value, str):
        return False
    parts = _first_components(value)
    if parts is None:
        return False
    a, b = parts
    # A component above 12 settles the order.
    return a <= 12 and b <= 12


def infer_date_format(values: list[Any]) -> tuple[str | None, bool]:
    """Pick the date format that explains the most values.

    Returns (format, ambiguous). `ambiguous` is True when both day-first and
    month-first parse every value - the user must choose.
    """
    samples = [v for v in values if not is_empty(v)][:200]
    if not samples:
        return None, False

    scores: dict[str, int] = {}
    for _, fmt in _DATE_FORMATS:
        hits = sum(1 for v in samples if isinstance(v, str) and _parse_with_format(v.strip(), fmt))
        if hits:
            scores[fmt] = hits

    if not scores:
        # Some values are already date objects (Excel date formatting).
        if any(isinstance(v, (dt.date, dt.datetime)) for v in samples):
            return "native", False
        return None, False

    best = max(scores.items(), key=lambda kv: kv[1])
    total = len(samples)
    if best[1] / total < 0.9:
        return None, False

    # Is there a rival format that also explains (nearly) everything?
    for fmt, hits in scores.items():
        if fmt == best[0]:
            continue
        if fmt in _AMBIGUOUS and best[0] in _AMBIGUOUS:
            if hits / total >= 0.9:
                # Only disambiguate if some value has a day component > 12.
                if any(
                    (p := _first_components(v)) and (p[0] > 12 or p[1] > 12)
                    for v in samples
                    if isinstance(v, str)
                ):
                    continue
                return best[0], True

    return best[0], False


# --- Boolean --------------------------------------------------------------

_TRUE = {"true", "yes", "y", "1", "t", "on"}
_FALSE = {"false", "no", "n", "0", "f", "off"}


def parse_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
    return None


# --- Column inference -----------------------------------------------------

DATA_TYPES = ("string", "integer", "float", "boolean", "date", "datetime")
SEMANTIC_ROLES = ("dimension", "measure", "temporal", "identifier", "boolean", "geo")

_STRONG_ID_RE = re.compile(
    r"(^id$|_id$|^id_|customerid|orderid|orderno|ordernumber|sku|uuid|"
    r"^zip$|postal|phone|email$|accountno|invoice)",
    re.IGNORECASE,
)
# Weaker signals - "Code" or "Ref" is usually a dimension unless it is unique.
_WEAK_ID_RE = re.compile(r"(^code$|_code$|^ref$|_ref$|^no$|_no$|number$)", re.IGNORECASE)
_MEASURE_NAME_RE = re.compile(
    r"(amount|price|qty|quantity|count|total|sum|revenue|sales|cost|profit|margin|"
    r"balance|fee|rate|value|score|units|orders?|invoices?|accounts?|transactions?|"
    r"spend|budget|target|actual|variance|tax|discount|shipping|weight|height|width|"
    r"duration|seconds|minutes|hours|days|visits|clicks|impressions|sessions|views|"
    r"leads|deals|tickets|subscribers|downloads|installs|users)",
    re.IGNORECASE,
)
_GEO_NAME_RE = re.compile(
    r"(country|country_code|iso2|iso3|city|state|province|territory|latitude|longitude|^lat$|^lon$)",
    re.IGNORECASE,
)
_UNIT_RE = re.compile(r"[\(\[]([A-Za-z%]{1,4})[\)\]]\s*$")


@dataclass
class ColumnType:
    data_type: str = "string"
    semantic_role: str = "dimension"
    unit: str | None = None
    parse_rate: float = 0.0
    ambiguous_date: bool = False
    date_format: str | None = None
    coerce: Any = None  # callable applied to a raw value


def _infer_unit(name: str) -> str | None:
    match = _UNIT_RE.search(name)
    if match:
        token = match.group(1)
        if token in {"USD", "EUR", "GBP", "MYR", "SGD", "AUD", "JPY"}:
            return token
        if token == "%":
            return "%"
    if "%" in name:
        return "%"
    for symbol in ("$", "€", "£", "¥"):
        if symbol in name:
            return symbol
    return None


def infer_column_type(name: str, values: list[Any]) -> ColumnType:
    """Infer the data type and semantic role of a column.

    `values` should be the raw cell values for that column.
    """
    non_null = [v for v in values if not is_empty(v)]
    total = len(values)
    result = ColumnType()
    if not non_null:
        result.coerce = lambda v: None
        return result

    # 1. Boolean - only if near-uniformly boolean.
    bool_hits = sum(1 for v in non_null if parse_bool(v) is not None)
    bool_distinct = len({parse_bool(v) for v in non_null if parse_bool(v) is not None})
    if bool_hits / len(non_null) >= 0.95 and bool_distinct <= 2:
        result.data_type = "boolean"
        result.semantic_role = "boolean"
        result.parse_rate = bool_hits / len(non_null)
        result.coerce = lambda v: parse_bool(v)
        return result

    # 2. Date / datetime.
    date_format, ambiguous = infer_date_format(non_null)
    if date_format:
        native = date_format == "native"
        parsed = [
            (v.date() if isinstance(v, dt.datetime) else v)
            if isinstance(v, (dt.date, dt.datetime))
            else parse_date(v)
            for v in non_null
        ]
        hits = sum(1 for p in parsed if p is not None)
        if hits / len(non_null) >= 0.9:
            result.data_type = "date"
            result.semantic_role = "temporal"
            result.parse_rate = hits / len(non_null)
            result.ambiguous_date = ambiguous
            result.date_format = date_format
            result.coerce = lambda v: parse_date(v)
            return result

    # 3. Integer.
    int_hits = sum(1 for v in non_null if parse_integer(v) is not None)
    if int_hits / len(non_null) >= 0.9:
        result.data_type = "integer"
        result.parse_rate = int_hits / len(non_null)
        result.coerce = lambda v: parse_integer(v)
    else:
        # 4. Float.
        float_hits = sum(1 for v in non_null if parse_number(v) is not None)
        if float_hits / len(non_null) >= 0.9:
            result.data_type = "float"
            result.parse_rate = float_hits / len(non_null)
            result.coerce = lambda v: parse_number(v)
        else:
            result.data_type = "string"
            result.parse_rate = 0.0
            result.coerce = lambda v: None if is_empty(v) else str(v).strip()

    # 5. Role, informed by the distinct ratio.
    distinct = len({repr(v) for v in non_null})
    ratio = distinct / len(non_null)
    row_count = len(non_null)
    key = normalize_key(name)
    numeric = result.data_type in {"integer", "float"}

    if _STRONG_ID_RE.search(key):
        result.semantic_role = "identifier"
    elif numeric:
        if _MEASURE_NAME_RE.search(key):
            result.semantic_role = "measure"
        elif ratio >= 0.9 and row_count >= 50:
            # Almost every row has a different number - that is an ID, not a
            # measure. Only judged once there are enough rows to be sure.
            result.semantic_role = "identifier"
        else:
            result.semantic_role = "measure"
    elif _WEAK_ID_RE.search(key) and ratio >= 0.5:
        result.semantic_role = "identifier"
    elif _GEO_NAME_RE.search(key) and _looks_like_geo_codes(non_null):
        result.semantic_role = "geo"
    else:
        result.semantic_role = "dimension"

    result.unit = _infer_unit(name)
    return result


def _looks_like_geo_codes(values: list[Any]) -> bool:
    """True when the values are plausibly country/region codes (ISO-ish)."""
    seen = 0
    for v in values[:50]:
        if not isinstance(v, str):
            return False
        text = v.strip()
        if len(text) == 2 and text.isalpha() and text.isupper():
            seen += 1
        elif len(text) == 3 and text.isalpha() and text.isupper():
            seen += 1
        else:
            return False
    return seen > 0
