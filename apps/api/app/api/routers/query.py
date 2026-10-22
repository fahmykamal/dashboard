"""Query endpoints.

The client sends a `QuerySpec` - never SQL and never a file path. The server
resolves column keys against the dataset's catalog and compiles the query.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_principal
from app.db.session import get_db
from app.services import datasets as dataset_service
from app.services.audit import record_audit
from app.services.query.builder import QueryValidationError
from app.services.query.runner import distinct_values, run_query
from app.services.query.spec import QueryResponse, QuerySpec
from app.services.storage import get_storage

router = APIRouter(prefix="/query", tags=["query"])


@router.post("", response_model=QueryResponse)
def run(
    spec: QuerySpec,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> QueryResponse:
    sheet = dataset_service.get_sheet(db, principal.tenant.id, spec.dataset_id, spec.sheet_id)
    catalog = dataset_service.build_catalog(db, spec.dataset_id, spec.sheet_id)
    glob = get_storage().parquet_glob(principal.tenant.id, spec.dataset_id, sheet.id)

    try:
        response = run_query(spec, catalog, glob)
    except QueryValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": exc.code, "message": exc.message, **exc.meta},
        ) from exc

    record_audit(
        db,
        principal.tenant.id,
        principal.user.id,
        "query.run",
        "dataset",
        spec.dataset_id,
        {"sheet_id": spec.sheet_id, "rows": response.meta.row_count},
    )
    db.commit()
    return response


@router.get("/values")
def values(
    dataset_id: str,
    sheet_id: str,
    key: str,
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=100, ge=1, le=500),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Distinct values of a column, for filter dropdowns."""
    sheet = dataset_service.get_sheet(db, principal.tenant.id, dataset_id, sheet_id)
    catalog = dataset_service.build_catalog(db, dataset_id, sheet_id)
    column = catalog.get(key)
    if column is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="That column does not exist."
        )

    glob = get_storage().parquet_glob(principal.tenant.id, dataset_id, sheet.id)
    return {
        "key": key,
        "name": column.name,
        "values": distinct_values(glob, column, search=search, limit=limit),
    }
