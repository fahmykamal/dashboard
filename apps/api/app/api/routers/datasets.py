"""Dataset endpoints.

The flow mirrors the import wizard:

    POST /datasets/upload   -> the file is stored and each sheet is profiled
    POST /datasets/{id}/ingest -> the user confirms, and sheets become Parquet
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import Principal, get_principal
from app.core.config import get_settings
from app.db.models import Dataset, DatasetColumn, DatasetSheet
from app.db.session import get_db
from app.schemas.dataset import (
    ColumnResponse,
    ColumnUpdate,
    DatasetCapabilities,
    DatasetResponse,
    DetectedSheetResponse,
    IngestRequest,
    PreviewResponse,
    SheetResponse,
    UploadResponse,
)
from app.services import datasets as dataset_service
from app.services.audit import record_audit
from app.services.charts.rules import available_chart_types
from app.services.ingest.reader import WorkbookError
from app.services.storage import get_storage

router = APIRouter(prefix="/datasets", tags=["datasets"])

ALLOWED_SUFFIXES = {".xlsx", ".xlsm", ".xlsb", ".xls", ".ods", ".csv"}


def _sheet_response(sheet: DatasetSheet) -> SheetResponse:
    return SheetResponse(
        id=sheet.id,
        ordinal=sheet.ordinal,
        name=sheet.name,
        is_visible=sheet.is_visible,
        header_row=sheet.header_row,
        data_start_row=sheet.data_start_row,
        row_count=sheet.row_count,
        column_count=sheet.column_count,
        columns=[ColumnResponse.model_validate(c) for c in sheet.columns],
    )


def _dataset_response(dataset: Dataset) -> DatasetResponse:
    return DatasetResponse(
        id=dataset.id,
        name=dataset.name,
        description=dataset.description,
        source_filename=dataset.source_filename,
        source_format=dataset.source_format,
        source_bytes=dataset.source_bytes,
        status=dataset.status,
        status_detail=dataset.status_detail,
        error_code=dataset.error_code,
        error_message=dataset.error_message,
        total_rows=dataset.total_rows,
        total_columns=dataset.total_columns,
        created_at=dataset.created_at,
        updated_at=dataset.updated_at,
        sheets=[_sheet_response(s) for s in dataset.sheets],
    )


def _load(db: Session, tenant_id: str, dataset_id: str) -> Dataset:
    dataset = db.scalar(
        select(Dataset)
        .options(selectinload(Dataset.sheets).selectinload(DatasetSheet.columns))
        .where(Dataset.id == dataset_id, Dataset.tenant_id == tenant_id)
    )
    if dataset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="That dataset does not exist."
        )
    return dataset


@router.post("/upload", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
async def upload(
    file: UploadFile = File(...),
    name: str | None = Form(default=None),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> UploadResponse:
    settings = get_settings()
    filename = file.filename or "upload"

    if not any(filename.lower().endswith(suffix) for suffix in ALLOWED_SUFFIXES):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported file type. Accepted: {', '.join(sorted(ALLOWED_SUFFIXES))}",
        )

    data = await file.read()
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That file is empty.")
    if len(data) > settings.max_upload_bytes:
        limit_mb = settings.max_upload_bytes / (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"That file is larger than the {limit_mb:.0f} MB limit.",
        )

    storage = get_storage()
    dataset = dataset_service.create_dataset(
        db,
        tenant_id=principal.tenant.id,
        name=name or filename,
        filename=filename,
        data=data,
        storage=storage,
    )

    source = storage.open_upload(
        principal.tenant.id, dataset.id, dataset.source_filename or "upload"
    )
    try:
        detected = dataset_service.detect_sheets(source)
    except WorkbookError as exc:
        dataset.status = "failed"
        dataset.error_code = exc.code
        dataset.error_message = exc.message
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    record_audit(
        db, principal.tenant.id, principal.user.id, "dataset.upload", "dataset", dataset.id
    )
    db.commit()
    db.refresh(dataset)

    return UploadResponse(
        dataset=_dataset_response(dataset),
        detected_sheets=[
            DetectedSheetResponse(
                name=s.name,
                ordinal=s.ordinal,
                header_row=s.header_row,
                data_start_row=s.data_start_row,
                column_count=s.column_count,
                row_count=s.row_count,
                preview_headers=s.preview_headers,
                preview_rows=s.preview_rows,
                score=s.score,
                skipped=s.skipped,
                skip_reason=s.skip_reason,
            )
            for s in detected
        ],
    )


@router.get("", response_model=list[DatasetResponse])
def list_datasets(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[DatasetResponse]:
    datasets = db.scalars(
        select(Dataset)
        .options(selectinload(Dataset.sheets).selectinload(DatasetSheet.columns))
        .where(Dataset.tenant_id == principal.tenant.id)
        .order_by(Dataset.created_at.desc())
    ).all()
    return [_dataset_response(d) for d in datasets]


@router.get("/{dataset_id}", response_model=DatasetResponse)
def get_one(
    dataset_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> DatasetResponse:
    return _dataset_response(_load(db, principal.tenant.id, dataset_id))


@router.post("/{dataset_id}/ingest", response_model=DatasetResponse)
def ingest(
    dataset_id: str,
    payload: IngestRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> DatasetResponse:
    dataset = _load(db, principal.tenant.id, dataset_id)

    selections = payload.sheets
    if not selections:
        # Default to every sheet that looked like data.
        source = get_storage().open_upload(
            principal.tenant.id, dataset.id, dataset.source_filename or "upload"
        )
        try:
            detected = dataset_service.detect_sheets(source)
        except WorkbookError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": exc.code, "message": exc.message},
            ) from exc
        selections = [
            dataset_service.SheetSelection(sheet_name=s.name, header_row=s.header_row)
            for s in detected
            if not s.skipped
        ]

    try:
        dataset_service.ingest_dataset(db, dataset, selections)
    except dataset_service.DatasetError as exc:
        db.commit()
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    record_audit(
        db, principal.tenant.id, principal.user.id, "dataset.ingest", "dataset", dataset.id
    )
    db.commit()
    db.refresh(dataset)
    return _dataset_response(dataset)


@router.get("/{dataset_id}/sheets/{sheet_id}/preview", response_model=PreviewResponse)
def preview(
    dataset_id: str,
    sheet_id: str,
    limit: int = 50,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> PreviewResponse:
    sheet = dataset_service.get_sheet(db, principal.tenant.id, dataset_id, sheet_id)
    columns = db.scalars(
        select(DatasetColumn)
        .where(DatasetColumn.sheet_id == sheet_id)
        .order_by(DatasetColumn.ordinal)
    ).all()

    import duckdb

    from app.services.query.builder import quote_ident

    glob = get_storage().parquet_glob(principal.tenant.id, dataset_id, sheet_id)
    if not columns:
        return PreviewResponse(sheet_id=sheet_id)

    select_parts = ", ".join(quote_ident(c.key) for c in columns)
    con = duckdb.connect()
    try:
        rows = con.execute(
            f"SELECT {select_parts} FROM read_parquet(?) LIMIT {int(limit)}", [glob]
        ).fetchall()
    finally:
        con.close()

    def jsonable(value):
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return value

    return PreviewResponse(
        sheet_id=sheet_id,
        headers=[c.name for c in columns],
        rows=[[jsonable(v) for v in row] for row in rows],
        row_count=sheet.row_count or 0,
    )


@router.get("/{dataset_id}/sheets/{sheet_id}/capabilities", response_model=DatasetCapabilities)
def capabilities(
    dataset_id: str,
    sheet_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> DatasetCapabilities:
    dataset_service.get_sheet(db, principal.tenant.id, dataset_id, sheet_id)
    catalog = dataset_service.build_catalog(db, dataset_id, sheet_id)
    return DatasetCapabilities(
        chart_types=available_chart_types(catalog),
        dimensions=[c.key for c in catalog.values() if c.semantic_role == "dimension"],
        measures=[c.key for c in catalog.values() if c.semantic_role == "measure"],
        temporal=[c.key for c in catalog.values() if c.semantic_role == "temporal"],
    )


@router.patch("/{dataset_id}/sheets/{sheet_id}/columns/{column_key}", response_model=ColumnResponse)
def update_column(
    dataset_id: str,
    sheet_id: str,
    column_key: str,
    payload: ColumnUpdate,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> ColumnResponse:
    dataset_service.get_sheet(db, principal.tenant.id, dataset_id, sheet_id)
    column = db.scalar(
        select(DatasetColumn).where(
            DatasetColumn.sheet_id == sheet_id, DatasetColumn.key == column_key
        )
    )
    if column is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="That column does not exist."
        )

    if payload.name is not None:
        column.name = payload.name
    if payload.data_type is not None:
        column.data_type = payload.data_type
    if payload.semantic_role is not None:
        column.semantic_role = payload.semantic_role
    if payload.unit is not None:
        column.unit = payload.unit
    column.is_user_adjusted = True

    record_audit(
        db,
        principal.tenant.id,
        principal.user.id,
        "dataset.column.update",
        "dataset_column",
        column.id,
    )
    db.commit()
    db.refresh(column)
    return ColumnResponse.model_validate(column)


@router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dataset(
    dataset_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> None:
    dataset = _load(db, principal.tenant.id, dataset_id)
    get_storage().delete_dataset(principal.tenant.id, dataset.id)
    db.delete(dataset)
    record_audit(
        db, principal.tenant.id, principal.user.id, "dataset.delete", "dataset", dataset_id
    )
    db.commit()
