"""Dashboard endpoints.

A dashboard is a JSON document. Saving one runs the chart validity rules
against the dataset schema; blocking issues are refused with per-widget detail,
non-blocking warnings are saved and rendered as an inline badge.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, get_principal
from app.db.models import Dashboard
from app.db.session import get_db
from app.schemas.dashboard import (
    DashboardConfig,
    DashboardDocument,
    DashboardSummary,
    WidgetIssue,
)
from app.services import datasets as dataset_service
from app.services.audit import record_audit
from app.services.charts.rules import validate_axes

router = APIRouter(prefix="/dashboards", tags=["dashboards"])


def _document(dashboard: Dashboard) -> DashboardDocument:
    return DashboardDocument(
        id=dashboard.id,
        config=DashboardConfig.model_validate(dashboard.config or {}),
        created_at=dashboard.created_at,
        updated_at=dashboard.updated_at,
    )


def _summary(dashboard: Dashboard) -> DashboardSummary:
    config = dashboard.config or {}
    widgets = config.get("widgets") or []
    return DashboardSummary(
        id=dashboard.id,
        title=config.get("title") or dashboard.name,
        description=dashboard.description,
        created_at=dashboard.created_at,
        updated_at=dashboard.updated_at,
        widget_count=len(widgets),
    )


def _validate(config: DashboardConfig, db: Session) -> list[WidgetIssue]:
    """Check every widget against its dataset's schema."""
    issues: list[WidgetIssue] = []
    catalogs: dict[tuple[str, str], dict] = {}

    for widget in config.widgets:
        if widget.query is None:
            continue
        # The widget may name its dataset either way; the query is the
        # authoritative source, so fall back to it rather than skipping
        # validation for a widget that simply forgot the redundant field.
        dataset_id = widget.datasetId or widget.query.dataset_id
        sheet_id = widget.sheetId or widget.query.sheet_id
        if not dataset_id or not sheet_id:
            continue
        cache_key = (dataset_id, sheet_id)
        if cache_key not in catalogs:
            try:
                catalogs[cache_key] = dataset_service.build_catalog(db, dataset_id, sheet_id)
            except Exception:  # noqa: BLE001 - a missing dataset is a widget issue
                catalogs[cache_key] = {}
        catalog = catalogs[cache_key]

        result = validate_axes(widget.type, widget.query.axes, catalog)
        for issue in result.issues:
            issues.append(
                WidgetIssue(
                    widget_id=widget.id,
                    code=issue.code,
                    message=issue.message,
                    blocking=issue.blocking,
                )
            )

    return issues


@router.get("", response_model=list[DashboardSummary])
def list_dashboards(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[DashboardSummary]:
    dashboards = db.scalars(
        select(Dashboard)
        .where(Dashboard.tenant_id == principal.tenant.id)
        .order_by(Dashboard.updated_at.desc())
    ).all()
    return [_summary(d) for d in dashboards]


@router.post("", response_model=DashboardDocument, status_code=status.HTTP_201_CREATED)
def create(
    config: DashboardConfig,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> DashboardDocument:
    issues = _validate(config, db)
    blocking = [issue for issue in issues if issue.blocking]
    if blocking:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Some widgets cannot be rendered.",
                "issues": [issue.model_dump() for issue in issues],
            },
        )

    dashboard = Dashboard(
        tenant_id=principal.tenant.id,
        name=config.title,
        description=config.description,
        config=config.model_dump(mode="json", by_alias=True),
        created_by=principal.user.id,
    )
    db.add(dashboard)
    db.flush()
    record_audit(
        db, principal.tenant.id, principal.user.id, "dashboard.create", "dashboard", dashboard.id
    )
    db.commit()
    db.refresh(dashboard)
    return _document(dashboard)


@router.get("/{dashboard_id}", response_model=DashboardDocument)
def get_one(
    dashboard_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> DashboardDocument:
    dashboard = db.scalar(
        select(Dashboard).where(
            Dashboard.id == dashboard_id, Dashboard.tenant_id == principal.tenant.id
        )
    )
    if dashboard is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="That dashboard does not exist."
        )
    return _document(dashboard)


@router.put("/{dashboard_id}", response_model=DashboardDocument)
def update(
    dashboard_id: str,
    config: DashboardConfig,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> DashboardDocument:
    dashboard = db.scalar(
        select(Dashboard).where(
            Dashboard.id == dashboard_id, Dashboard.tenant_id == principal.tenant.id
        )
    )
    if dashboard is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="That dashboard does not exist."
        )

    issues = _validate(config, db)
    blocking = [issue for issue in issues if issue.blocking]
    if blocking:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Some widgets cannot be rendered.",
                "issues": [issue.model_dump() for issue in issues],
            },
        )

    dashboard.name = config.title
    dashboard.description = config.description
    dashboard.config = config.model_dump(mode="json", by_alias=True)
    dashboard.version = (dashboard.version or 1) + 1

    record_audit(
        db, principal.tenant.id, principal.user.id, "dashboard.update", "dashboard", dashboard.id
    )
    db.commit()
    db.refresh(dashboard)
    return _document(dashboard)


@router.post(
    "/{dashboard_id}/duplicate",
    response_model=DashboardDocument,
    status_code=status.HTTP_201_CREATED,
)
def duplicate(
    dashboard_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> DashboardDocument:
    source = db.scalar(
        select(Dashboard).where(
            Dashboard.id == dashboard_id, Dashboard.tenant_id == principal.tenant.id
        )
    )
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="That dashboard does not exist."
        )

    config = DashboardConfig.model_validate(source.config or {})
    config.title = f"{config.title} (copy)"
    for widget in config.widgets:
        widget.id = f"w_{widget.id[2:]}{len(config.widgets)}"[-10:]

    dashboard = Dashboard(
        tenant_id=principal.tenant.id,
        name=config.title,
        description=config.description,
        config=config.model_dump(mode="json", by_alias=True),
        created_by=principal.user.id,
    )
    db.add(dashboard)
    db.flush()
    record_audit(
        db, principal.tenant.id, principal.user.id, "dashboard.duplicate", "dashboard", dashboard.id
    )
    db.commit()
    db.refresh(dashboard)
    return _document(dashboard)


@router.delete("/{dashboard_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(
    dashboard_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Response:
    dashboard = db.scalar(
        select(Dashboard).where(
            Dashboard.id == dashboard_id, Dashboard.tenant_id == principal.tenant.id
        )
    )
    if dashboard is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="That dashboard does not exist."
        )
    db.delete(dashboard)
    record_audit(
        db, principal.tenant.id, principal.user.id, "dashboard.delete", "dashboard", dashboard_id
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
