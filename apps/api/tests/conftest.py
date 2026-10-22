"""Shared pytest fixtures.

The environment is configured *before* any application module is imported, so
the engine and storage paths point at a throwaway directory rather than the
developer's real data.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

_TEST_ROOT = Path(tempfile.gettempdir()) / "dashboard-api-tests"
os.environ["DASH_DATABASE_URL"] = f"sqlite:///{(_TEST_ROOT / 'test.db').as_posix()}"
os.environ["DASH_STORAGE_ROOT"] = (_TEST_ROOT / "storage").as_posix()
os.environ["DASH_DEBUG"] = "true"

from app.core.config import get_settings  # noqa: E402
from app.db.session import init_db  # noqa: E402
from app.services.ingest.pipeline import IngestResult, ingest_workbook  # noqa: E402
from app.services.query.builder import CatalogColumn  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
MESSY = FIXTURES / "messy_sales.xlsx"


@pytest.fixture(scope="session", autouse=True)
def _clean_test_environment() -> None:
    shutil.rmtree(_TEST_ROOT, ignore_errors=True)
    _TEST_ROOT.mkdir(parents=True, exist_ok=True)
    get_settings.cache_clear()
    init_db()
    yield
    shutil.rmtree(_TEST_ROOT, ignore_errors=True)


@pytest.fixture(scope="session")
def messy_workbook_path() -> Path:
    if not MESSY.exists():
        from tests.fixtures.make_fixtures import build

        build(MESSY)
    return MESSY


@pytest.fixture(scope="session")
def messy_ingest(messy_workbook_path: Path) -> tuple[IngestResult, Path]:
    """Ingest the messy fixture once per session into a temp directory."""
    tmp = Path(tempfile.mkdtemp(prefix="dashboard-test-"))
    result = ingest_workbook(messy_workbook_path, tmp)
    yield result, tmp
    shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture(scope="session")
def messy_catalog(messy_ingest) -> dict[str, CatalogColumn]:
    result, _ = messy_ingest
    catalog: dict[str, CatalogColumn] = {}
    for sheet in result.sheets:
        for column in sheet.columns:
            catalog[column.key] = CatalogColumn(
                key=column.key,
                physical_name=column.key,
                name=column.name,
                data_type=column.data_type,
                semantic_role=column.semantic_role,
                unit=column.unit,
                distinct_count=column.distinct_count,
            )
    return catalog


@pytest.fixture(scope="session")
def messy_glob(messy_ingest) -> str:
    result, tmp = messy_ingest
    sheet = result.sheets[0]
    return str(tmp / f"sheet_{sheet.ordinal}" / "*.parquet")
