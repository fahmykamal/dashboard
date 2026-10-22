"""Dataset persistence.

Two steps, matching the import wizard:

1. **Upload** - the file is stored and each sheet is *profiled for shape only*
   (where is the header, how wide is the sheet). Nothing is materialised yet.
2. **Ingest** - the user confirms which sheets and header rows are right, and the
   chosen sheets are converted to Parquet with full column typing.

Keeping these separate is what lets the wizard show the user what was detected
and let them correct it before anything is committed.
"""

from __future__ import annotations

import contextlib
import hashlib
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Dataset, DatasetColumn, DatasetSheet
from app.schemas.dataset import SheetSelection
from app.services.ingest.detect import detect_region, normalize_key, score_sheet
from app.services.ingest.pipeline import IngestResult, ingest_workbook
from app.services.ingest.reader import WorkbookError, open_workbook
from app.services.query.builder import CatalogColumn
from app.services.storage import Storage, get_storage


class DatasetError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass
class DetectedSheet:
    name: str
    ordinal: int
    header_row: int
    data_start_row: int
    column_count: int
    row_count: int
    preview_headers: list[str]
    preview_rows: list[list]
    score: float
    skipped: bool = False
    skip_reason: str | None = None


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def detect_sheets(path: Path) -> list[DetectedSheet]:
    """Profile every sheet's shape without materialising anything."""
    workbook = open_workbook(path)
    detected: list[DetectedSheet] = []

    for sheet in workbook.sheets:
        region = detect_region(sheet)
        headers = region.header_values[: region.last_column + 1]
        preview = [list(row) for row in region.data_rows[:8]]

        skip_reason = None
        if not region.data_rows:
            skip_reason = "This sheet has no data rows."
        elif len(headers) < 2:
            skip_reason = "This sheet looks like notes, not data."

        detected.append(
            DetectedSheet(
                name=sheet.name,
                ordinal=sheet.ordinal,
                header_row=region.header_row,
                data_start_row=region.data_start_row,
                column_count=len(headers),
                row_count=len(region.data_rows),
                preview_headers=headers,
                preview_rows=preview,
                score=score_sheet(sheet),
                skipped=skip_reason is not None,
                skip_reason=skip_reason,
            )
        )

    return detected


def create_dataset(
    db: Session,
    tenant_id: str,
    name: str,
    filename: str,
    data: bytes,
    storage: Storage | None = None,
) -> Dataset:
    storage = storage or get_storage()

    dataset = Dataset(
        tenant_id=tenant_id,
        name=name,
        source_filename=filename,
        source_format=Path(filename).suffix.lstrip(".").lower(),
        source_bytes=len(data),
        source_sha256=sha256_of(data),
        status="uploaded",
    )
    db.add(dataset)
    db.flush()

    storage.save_upload(tenant_id, dataset.id, filename, data)
    return dataset


def get_dataset(db: Session, tenant_id: str, dataset_id: str) -> Dataset:
    dataset = db.scalar(
        select(Dataset).where(Dataset.id == dataset_id, Dataset.tenant_id == tenant_id)
    )
    if dataset is None:
        raise DatasetError("DATASET_NOT_FOUND", "That dataset does not exist.", 404)
    return dataset


def get_sheet(db: Session, tenant_id: str, dataset_id: str, sheet_id: str) -> DatasetSheet:
    sheet = db.scalar(
        select(DatasetSheet)
        .join(Dataset, Dataset.id == DatasetSheet.dataset_id)
        .where(
            DatasetSheet.id == sheet_id,
            DatasetSheet.dataset_id == dataset_id,
            Dataset.tenant_id == tenant_id,
        )
    )
    if sheet is None:
        raise DatasetError("SHEET_NOT_FOUND", "That sheet does not exist.", 404)
    return sheet


def build_catalog(db: Session, dataset_id: str, sheet_id: str) -> dict[str, CatalogColumn]:
    """The server's view of a sheet's columns, for query compilation."""
    columns = db.scalars(
        select(DatasetColumn).where(
            DatasetColumn.dataset_id == dataset_id,
            DatasetColumn.sheet_id == sheet_id,
        )
    ).all()
    return {
        column.key: CatalogColumn(
            key=column.key,
            physical_name=column.key,
            name=column.name,
            data_type=column.data_type,
            semantic_role=column.semantic_role,
            unit=column.unit,
            distinct_count=column.distinct_count or 0,
        )
        for column in columns
    }


def persist_sheets(db: Session, dataset: Dataset, sheets: list[DatasetSheet]) -> None:
    for sheet in sheets:
        db.add(sheet)


def ingest_dataset(
    db: Session,
    dataset: Dataset,
    selections: list[SheetSelection],
    storage: Storage | None = None,
) -> Dataset:
    """Convert the selected sheets to Parquet and record their columns."""
    storage = storage or get_storage()
    source = storage.open_upload(dataset.tenant_id, dataset.id, dataset.source_filename or "upload")
    if not source.exists():
        raise DatasetError("SOURCE_MISSING", "The uploaded file is no longer available.", 410)

    header_overrides = {
        selection.sheet_name: selection.header_row
        for selection in selections
        if selection.header_row
    }
    sheet_names = [selection.sheet_name for selection in selections] or None

    try:
        result = ingest_workbook(
            source,
            storage.dataset_dir(dataset.tenant_id, dataset.id) / "sheets",
            sheet_names=sheet_names,
            header_rows=header_overrides or None,
        )
    except WorkbookError as exc:
        dataset.status = "failed"
        dataset.error_code = exc.code
        dataset.error_message = exc.message
        db.flush()
        raise DatasetError(exc.code, exc.message, 422) from exc

    _persist_result(db, dataset, result, storage)
    return dataset


def _persist_result(
    db: Session,
    dataset: Dataset,
    result: IngestResult,
    storage: Storage,
) -> None:
    # Replace any previous attempt.
    for existing in list(dataset.sheets):
        db.delete(existing)
    db.flush()

    for ingested in result.sheets:
        sheet = DatasetSheet(
            dataset_id=dataset.id,
            ordinal=ingested.ordinal,
            name=ingested.name,
            normalized_name=normalize_key(ingested.name),
            is_visible=True,
            header_row=ingested.header_row,
            data_start_row=ingested.data_start_row,
            row_count=ingested.row_count,
            column_count=ingested.column_count,
        )
        db.add(sheet)
        db.flush()

        # The pipeline writes Parquet under a provisional `sheet_{ordinal}`
        # directory; move it under the sheet's own id.
        target_dir = storage.sheet_dir(dataset.tenant_id, dataset.id, sheet.id)
        _move_parquet(
            storage.dataset_dir(dataset.tenant_id, dataset.id)
            / "sheets"
            / f"sheet_{ingested.ordinal}",
            target_dir,
        )
        sheet.parquet_dir = str(target_dir)

        for column in ingested.columns:
            db.add(
                DatasetColumn(
                    dataset_id=dataset.id,
                    sheet_id=sheet.id,
                    ordinal=column.ordinal,
                    source_name=column.source_name,
                    name=column.name,
                    key=column.key,
                    data_type=column.data_type,
                    semantic_role=column.semantic_role,
                    unit=column.unit,
                    null_count=column.null_count,
                    distinct_count=column.distinct_count,
                    distinct_exact=column.distinct_exact,
                    min_value=column.min_value,
                    max_value=column.max_value,
                    mean_value=column.mean_value,
                    stddev_value=column.stddev_value,
                    top_values=column.top_values,
                    sample_values=column.sample_values,
                    is_user_adjusted=False,
                )
            )

    dataset.status = "ready"
    dataset.status_detail = None
    dataset.error_code = None
    dataset.error_message = None
    dataset.total_rows = result.total_rows
    dataset.total_columns = result.total_columns
    dataset.source_format = result.source_format
    db.flush()


def _move_parquet(source_dir: Path, target_dir: Path) -> None:
    """Move Parquet files from a provisional directory to the sheet's own."""
    if not source_dir.exists():
        return
    target_dir.mkdir(parents=True, exist_ok=True)
    for parquet in source_dir.glob("*.parquet"):
        parquet.replace(target_dir / parquet.name)
    # Drop the now-empty provisional directory.
    with contextlib.suppress(OSError):
        source_dir.rmdir()
