"""API tests.

These exercise the whole vertical slice: register, upload a messy spreadsheet,
confirm the import, query it, and build a dashboard from it. The tenant
isolation tests are the important ones - they are the property that must not
regress.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    with TestClient(create_app()) as test_client:
        yield test_client


def register(client: TestClient, email: str, name: str = "Tester") -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "CorrectHorseBattery9",
            "name": name,
            "workspace_name": f"{name}'s workspace",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture(scope="module")
def account(client: TestClient) -> dict:
    return register(client, "owner@example.com", "Owner")


@pytest.fixture(scope="module")
def ingested(client: TestClient, account: dict, messy_workbook_path: Path) -> dict:
    """Upload and ingest the messy fixture, returning the dataset."""
    data = messy_workbook_path.read_bytes()
    response = client.post(
        "/api/v1/datasets/upload",
        files={"file": ("messy_sales.xlsx", io.BytesIO(data), "application/vnd.ms-excel")},
    )
    assert response.status_code == 201, response.text
    upload = response.json()

    selections = [
        {"sheet_name": sheet["name"], "header_row": sheet["header_row"]}
        for sheet in upload["detected_sheets"]
        if not sheet["skipped"]
    ]
    ingest = client.post(
        f"/api/v1/datasets/{upload['dataset']['id']}/ingest",
        json={"sheets": selections},
    )
    assert ingest.status_code == 200, ingest.text
    return ingest.json()


class TestAuth:
    def test_health_is_public(self, client: TestClient):
        assert client.get("/health").status_code == 200

    def test_register_sets_a_session_cookie(self, client: TestClient):
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": "fresh@example.com",
                "password": "CorrectHorseBattery9",
                "name": "Fresh",
            },
        )
        assert response.status_code == 201
        assert "dashboard_session" in response.cookies
        body = response.json()
        assert body["user"]["email"] == "fresh@example.com"
        assert body["user"]["tenant"]["id"]

    def test_weak_password_is_refused(self, client: TestClient):
        response = client.post(
            "/api/v1/auth/register",
            json={"email": "weak@example.com", "password": "short", "name": "Weak"},
        )
        assert response.status_code == 422

    def test_duplicate_email_is_refused(self, client: TestClient, account: dict):
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": "owner@example.com",
                "password": "CorrectHorseBattery9",
                "name": "Impostor",
            },
        )
        assert response.status_code == 409

    def test_login_and_me(self, client: TestClient, account: dict):
        client.post("/api/v1/auth/logout")
        response = client.post(
            "/api/v1/auth/login",
            json={"email": "owner@example.com", "password": "CorrectHorseBattery9"},
        )
        assert response.status_code == 200
        me = client.get("/api/v1/auth/me")
        assert me.status_code == 200
        assert me.json()["email"] == "owner@example.com"

    def test_wrong_password_is_refused(self, client: TestClient, account: dict):
        response = client.post(
            "/api/v1/auth/login",
            json={"email": "owner@example.com", "password": "WrongPassword123"},
        )
        assert response.status_code == 401

    def test_unauthenticated_requests_are_refused(self):
        # A separate client, so the signed-in session is untouched.
        with TestClient(create_app()) as anonymous:
            assert anonymous.get("/api/v1/datasets").status_code == 401
            assert anonymous.get("/api/v1/auth/me").status_code == 401
            assert anonymous.get("/api/v1/dashboards").status_code == 401
            assert anonymous.post("/api/v1/query", json={}).status_code == 401


class TestDatasets:
    def test_upload_detects_sheets(self, client: TestClient, account: dict):
        data = (Path(__file__).parent / "fixtures" / "messy_sales.xlsx").read_bytes()
        response = client.post(
            "/api/v1/datasets/upload",
            files={"file": ("messy_sales.xlsx", io.BytesIO(data), "application/octet-stream")},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        names = [sheet["name"] for sheet in body["detected_sheets"]]
        assert names == ["Read Me", "Regional Detail", "Summary"]

        detail = next(s for s in body["detected_sheets"] if s["name"] == "Regional Detail")
        assert detail["header_row"] == 3
        assert detail["row_count"] == 400

        readme = next(s for s in body["detected_sheets"] if s["name"] == "Read Me")
        assert readme["skipped"] is True
        assert readme["skip_reason"]

    def test_unsupported_format_is_refused(self, client: TestClient, account: dict):
        response = client.post(
            "/api/v1/datasets/upload",
            files={"file": ("notes.txt", io.BytesIO(b"hello"), "text/plain")},
        )
        assert response.status_code == 415

    def test_empty_file_is_refused(self, client: TestClient, account: dict):
        response = client.post(
            "/api/v1/datasets/upload",
            files={"file": ("empty.xlsx", io.BytesIO(b""), "application/octet-stream")},
        )
        assert response.status_code == 400

    def test_ingest_produces_ready_dataset(self, client: TestClient, ingested: dict):
        assert ingested["status"] == "ready"
        assert ingested["total_rows"] == 412
        sheet_names = [s["name"] for s in ingested["sheets"]]
        assert sheet_names == ["Regional Detail", "Summary"]

        detail = next(s for s in ingested["sheets"] if s["name"] == "Regional Detail")
        roles = {c["key"]: c["semantic_role"] for c in detail["columns"]}
        assert roles["revenue"] == "measure"
        assert roles["orderdate"] == "temporal"
        assert roles["region"] == "dimension"

    def test_preview_returns_rows(self, client: TestClient, ingested: dict):
        sheet = next(s for s in ingested["sheets"] if s["name"] == "Regional Detail")
        response = client.get(
            f"/api/v1/datasets/{ingested['id']}/sheets/{sheet['id']}/preview",
            params={"limit": 5},
        )
        assert response.status_code == 200
        body = response.json()
        assert len(body["headers"]) == 11
        assert len(body["rows"]) == 5
        assert body["rows"][0][0] in {"North", "South", "East", "West", "Central"}

    def test_capabilities_list_chart_types(self, client: TestClient, ingested: dict):
        sheet = next(s for s in ingested["sheets"] if s["name"] == "Regional Detail")
        response = client.get(
            f"/api/v1/datasets/{ingested['id']}/sheets/{sheet['id']}/capabilities"
        )
        assert response.status_code == 200
        types = {t["type"]: t for t in response.json()["chart_types"]}
        assert types["bar"]["enabled"] is True
        # Three measures, so a scatter is possible; no country codes, so a map
        # is not.
        assert types["scatter"]["enabled"] is True
        assert types["map"]["enabled"] is False
        assert types["map"]["reason"]

    def test_column_can_be_corrected(self, client: TestClient, ingested: dict):
        sheet = next(s for s in ingested["sheets"] if s["name"] == "Regional Detail")
        response = client.patch(
            f"/api/v1/datasets/{ingested['id']}/sheets/{sheet['id']}/columns/notes",
            json={"semantic_role": "identifier"},
        )
        assert response.status_code == 200
        assert response.json()["semantic_role"] == "identifier"
        assert response.json()["is_user_adjusted"] is True


class TestQuery:
    def _spec(self, dataset_id: str, sheet_id: str, **kwargs) -> dict:
        spec = {
            "dataset_id": dataset_id,
            "sheet_id": sheet_id,
            "axes": {
                "x": {"key": "region"},
                "y": [{"key": "revenue", "agg": "sum"}],
            },
            "limit": 100,
        }
        spec.update(kwargs)
        return spec

    def test_query_returns_data(self, client: TestClient, ingested: dict):
        sheet = next(s for s in injected_sheets(ingested) if s["name"] == "Regional Detail")
        response = client.post("/api/v1/query", json=self._spec(ingested["id"], sheet["id"]))
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["meta"]["row_count"] == 6
        assert body["columns"][0]["key"] == "x"

    def test_unknown_column_is_refused(self, client: TestClient, ingested: dict):
        sheet = next(s for s in injected_sheets(ingested) if s["name"] == "Regional Detail")
        spec = self._spec(ingested["id"], sheet["id"])
        spec["axes"]["x"] = {"key": "does_not_exist"}
        response = client.post("/api/v1/query", json=spec)
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "COLUMN_NOT_FOUND"

    def test_measure_cannot_be_an_axis(self, client: TestClient, ingested: dict):
        sheet = next(s for s in injected_sheets(ingested) if s["name"] == "Regional Detail")
        spec = self._spec(ingested["id"], sheet["id"])
        spec["axes"]["x"] = {"key": "revenue"}
        response = client.post("/api/v1/query", json=spec)
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "COLUMN_ROLE_MISMATCH"

    def test_filter_value_is_not_interpolated(self, client: TestClient, ingested: dict):
        sheet = next(s for s in injected_sheets(ingested) if s["name"] == "Regional Detail")
        spec = self._spec(ingested["id"], sheet["id"])
        spec["filters"] = [{"key": "region", "op": "eq", "value": "North'; DROP TABLE x --"}]
        response = client.post("/api/v1/query", json=spec)
        assert response.status_code == 200
        assert response.json()["meta"]["row_count"] == 0

    def test_distinct_values_for_filter_dropdown(self, client: TestClient, ingested: dict):
        sheet = next(s for s in injected_sheets(ingested) if s["name"] == "Regional Detail")
        response = client.get(
            "/api/v1/query/values",
            params={
                "dataset_id": ingested["id"],
                "sheet_id": sheet["id"],
                "key": "region",
            },
        )
        assert response.status_code == 200
        values = {v["value"] for v in response.json()["values"]}
        assert "North" in values


class TestDashboards:
    def _config(self, dataset_id: str, sheet_id: str) -> dict:
        return {
            "version": 1,
            "title": "Sales review",
            "widgets": [
                {
                    "id": "w_1",
                    "type": "bar",
                    "title": "Revenue by region",
                    "datasetId": dataset_id,
                    "sheetId": sheet_id,
                    "query": {
                        "dataset_id": dataset_id,
                        "sheet_id": sheet_id,
                        "axes": {
                            "x": {"key": "region"},
                            "y": [{"key": "revenue", "agg": "sum"}],
                        },
                    },
                    "layout": {"x": 0, "y": 0, "w": 12, "h": 6},
                }
            ],
        }

    def test_create_and_read(self, client: TestClient, ingested: dict):
        sheet = next(s for s in injected_sheets(ingested) if s["name"] == "Regional Detail")
        response = client.post("/api/v1/dashboards", json=self._config(ingested["id"], sheet["id"]))
        assert response.status_code == 201, response.text
        dashboard = response.json()
        assert dashboard["config"]["title"] == "Sales review"
        assert len(dashboard["config"]["widgets"]) == 1

        fetched = client.get(f"/api/v1/dashboards/{dashboard['id']}")
        assert fetched.status_code == 200
        assert fetched.json()["config"]["widgets"][0]["type"] == "bar"

    def test_invalid_widget_is_refused(self, client: TestClient, ingested: dict):
        sheet = next(s for s in injected_sheets(ingested) if s["name"] == "Regional Detail")
        config = self._config(ingested["id"], sheet["id"])
        config["widgets"][0]["query"]["axes"]["x"] = {"key": "revenue"}
        response = client.post("/api/v1/dashboards", json=config)
        assert response.status_code == 422
        issues = response.json()["detail"]["issues"]
        assert any(issue["code"] == "NEEDS_DIMENSION" for issue in issues)
        assert any(issue["widget_id"] == "w_1" for issue in issues)

    def test_missing_column_is_refused(self, client: TestClient, ingested: dict):
        sheet = next(s for s in injected_sheets(ingested) if s["name"] == "Regional Detail")
        config = self._config(ingested["id"], sheet["id"])
        config["widgets"][0]["query"]["axes"]["x"] = {"key": "ghost"}
        response = client.post("/api/v1/dashboards", json=config)
        assert response.status_code == 422
        assert response.json()["detail"]["issues"][0]["code"] == "COLUMN_NOT_FOUND"


class TestTenantIsolation:
    def test_another_tenant_cannot_see_the_dataset(self, client: TestClient, ingested: dict):
        register(client, "intruder@example.com", "Intruder")
        response = client.get(f"/api/v1/datasets/{ingested['id']}")
        assert response.status_code == 404

    def test_another_tenant_cannot_query_the_dataset(self, client: TestClient, ingested: dict):
        register(client, "intruder2@example.com", "Intruder2")
        sheet = next(s for s in injected_sheets(ingested) if s["name"] == "Regional Detail")
        response = client.post(
            "/api/v1/query",
            json={
                "dataset_id": ingested["id"],
                "sheet_id": sheet["id"],
                "axes": {"x": {"key": "region"}, "y": [{"key": "revenue"}]},
            },
        )
        assert response.status_code == 404

    def test_another_tenant_cannot_see_the_dashboard(self, client: TestClient, ingested: dict):
        sheet = next(s for s in injected_sheets(ingested) if s["name"] == "Regional Detail")
        created = client.post(
            "/api/v1/dashboards", json=self._dashboard_config(ingested["id"], sheet["id"])
        ).json()

        register(client, "intruder3@example.com", "Intruder3")
        assert client.get(f"/api/v1/dashboards/{created['id']}").status_code == 404
        assert (
            client.put(
                f"/api/v1/dashboards/{created['id']}",
                json=self._dashboard_config(ingested["id"], sheet["id"]),
            ).status_code
            == 404
        )
        assert client.delete(f"/api/v1/dashboards/{created['id']}").status_code == 404

    @staticmethod
    def _dashboard_config(dataset_id: str, sheet_id: str) -> dict:
        return {
            "version": 1,
            "title": "Someone else's dashboard",
            "widgets": [
                {
                    "id": "w_1",
                    "type": "bar",
                    "datasetId": dataset_id,
                    "sheetId": sheet_id,
                    "query": {
                        "dataset_id": dataset_id,
                        "sheet_id": sheet_id,
                        "axes": {
                            "x": {"key": "region"},
                            "y": [{"key": "revenue", "agg": "sum"}],
                        },
                    },
                }
            ],
        }


def injected_sheets(ingested: dict) -> list[dict]:
    return ingested["sheets"]
