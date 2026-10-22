"""Storage abstraction.

Local filesystem in development, S3-compatible in production. The interface is
deliberately tiny - the ingest pipeline writes bytes, the query layer reads
Parquet - so swapping the backend touches nothing else.

Layout (docs/01-data-model.md section 3):

    {root}/tenants/{tenant_id}/datasets/{dataset_id}/source/{uuid}/{filename}
    {root}/tenants/{tenant_id}/datasets/{dataset_id}/sheets/{sheet_id}/*.parquet
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


class Storage(Protocol):
    def dataset_dir(self, tenant_id: str, dataset_id: str) -> Path: ...
    def save_upload(self, tenant_id: str, dataset_id: str, filename: str, data: bytes) -> Path: ...
    def open_upload(self, tenant_id: str, dataset_id: str, filename: str) -> Path: ...
    def sheet_dir(self, tenant_id: str, dataset_id: str, sheet_id: str) -> Path: ...
    def parquet_glob(self, tenant_id: str, dataset_id: str, sheet_id: str) -> str: ...
    def delete_dataset(self, tenant_id: str, dataset_id: str) -> None: ...


class LocalStorage:
    def __init__(self, root: Path | None = None) -> None:
        settings = get_settings()
        self.root = (root or settings.storage_path)
        self.root.mkdir(parents=True, exist_ok=True)

    # -- paths --------------------------------------------------------------

    def tenant_dir(self, tenant_id: str) -> Path:
        return self.root / "tenants" / tenant_id

    def dataset_dir(self, tenant_id: str, dataset_id: str) -> Path:
        return self.tenant_dir(tenant_id) / "datasets" / dataset_id

    def sheet_dir(self, tenant_id: str, dataset_id: str, sheet_id: str) -> Path:
        return self.dataset_dir(tenant_id, dataset_id) / "sheets" / sheet_id

    # -- writes -------------------------------------------------------------

    def save_upload(self, tenant_id: str, dataset_id: str, filename: str, data: bytes) -> Path:
        safe = Path(filename).name or "upload"
        target_dir = self.dataset_dir(tenant_id, dataset_id) / "source" / str(uuid.uuid4())
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / safe
        path.write_bytes(data)
        return path

    def open_upload(self, tenant_id: str, dataset_id: str, filename: str) -> Path:
        safe = Path(filename).name or "upload"
        return self.dataset_dir(tenant_id, dataset_id) / "source" / safe

    # -- reads --------------------------------------------------------------

    def parquet_glob(self, tenant_id: str, dataset_id: str, sheet_id: str) -> str:
        directory = self.sheet_dir(tenant_id, dataset_id, sheet_id)
        return str(directory / "*.parquet")

    def existing_parquet_files(
        self, tenant_id: str, dataset_id: str, sheet_id: str
    ) -> list[Path]:
        directory = self.sheet_dir(tenant_id, dataset_id, sheet_id)
        return sorted(directory.glob("*.parquet"))

    # -- deletes ------------------------------------------------------------

    def delete_dataset(self, tenant_id: str, dataset_id: str) -> None:
        directory = self.dataset_dir(tenant_id, dataset_id)
        if directory.exists():
            shutil.rmtree(directory, ignore_errors=True)


_storage: LocalStorage | None = None


def get_storage() -> LocalStorage:
    global _storage
    if _storage is None:
        _storage = LocalStorage()
    return _storage
