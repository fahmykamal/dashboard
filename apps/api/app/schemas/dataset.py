"""Dataset API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Base(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class TopValue(Base):
    value: Any = None
    count: int = 0


class ColumnResponse(Base):
    id: str
    ordinal: int
    source_name: str
    name: str
    key: str
    data_type: str
    semantic_role: str
    unit: str | None = None
    null_count: int | None = None
    distinct_count: int | None = None
    distinct_exact: bool = True
    min_value: str | None = None
    max_value: str | None = None
    mean_value: float | None = None
    stddev_value: float | None = None
    top_values: list[TopValue] = Field(default_factory=list)
    sample_values: list[Any] = Field(default_factory=list)
    is_user_adjusted: bool = False


class ColumnUpdate(Base):
    """A user correction to an inferred column."""

    name: str | None = None
    data_type: str | None = None
    semantic_role: str | None = None
    unit: str | None = None


class SheetResponse(Base):
    id: str
    ordinal: int
    name: str
    is_visible: bool = True
    header_row: int = 1
    data_start_row: int = 1
    row_count: int | None = None
    column_count: int | None = None
    columns: list[ColumnResponse] = Field(default_factory=list)


class DatasetResponse(Base):
    id: str
    name: str
    description: str | None = None
    source_filename: str | None = None
    source_format: str | None = None
    source_bytes: int = 0
    status: str = "uploaded"
    status_detail: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    total_rows: int | None = None
    total_columns: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    sheets: list[SheetResponse] = Field(default_factory=list)


class DetectedSheetResponse(Base):
    name: str
    ordinal: int
    header_row: int
    data_start_row: int
    column_count: int
    row_count: int
    preview_headers: list[str] = Field(default_factory=list)
    preview_rows: list[list[Any]] = Field(default_factory=list)
    score: float = 0.0
    skipped: bool = False
    skip_reason: str | None = None


class UploadResponse(Base):
    dataset: DatasetResponse
    detected_sheets: list[DetectedSheetResponse] = Field(default_factory=list)


class SheetSelection(Base):
    """The user's confirmation of what to ingest."""

    sheet_name: str
    header_row: int | None = Field(default=None, ge=1, le=1000)


class IngestRequest(Base):
    sheets: list[SheetSelection] = Field(default_factory=list)


class PreviewResponse(Base):
    sheet_id: str
    headers: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0


class ChartTypeAvailability(Base):
    type: str
    enabled: bool
    reason: str | None = None


class DatasetCapabilities(Base):
    chart_types: list[ChartTypeAvailability] = Field(default_factory=list)
    dimensions: list[str] = Field(default_factory=list)
    measures: list[str] = Field(default_factory=list)
    temporal: list[str] = Field(default_factory=list)
