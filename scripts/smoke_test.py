"""End-to-end smoke test against a running API.

Walks the path a user takes: register, upload the messy fixture, confirm the
sheets, query the data, then build a dashboard with a widget.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
import uuid
from http.cookiejar import CookieJar
from pathlib import Path

BASE = "http://127.0.0.1:8000/api/v1"
FIXTURE = Path(__file__).resolve().parents[1] / "apps" / "api" / "tests" / "fixtures" / "messy_sales.xlsx"

jar = CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


class Failure(Exception):
    pass


def call(method: str, path: str, payload=None, expect=200, raw=None, content_type=None):
    url = f"{BASE}{path}"
    if raw is not None:
        body = raw
        headers = {"Content-Type": content_type}
    elif payload is not None:
        body = json.dumps(payload).encode()
        headers = {"Content-Type": "application/json"}
    else:
        body = None
        headers = {}

    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with opener.open(request) as response:
            text = response.read().decode()
            status = response.status
    except urllib.error.HTTPError as error:
        text = error.read().decode()
        status = error.code

    if status != expect:
        raise Failure(f"{method} {path} -> {status} (expected {expect}): {text[:400]}")

    return json.loads(text) if text else None


def multipart(field: str, filename: str, content: bytes, mime: str) -> tuple[bytes, str]:
    boundary = f"----smoke{uuid.uuid4().hex}"
    body = b"".join(
        [
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'.encode(),
            f"Content-Type: {mime}\r\n\r\n".encode(),
            content,
            f"\r\n--{boundary}--\r\n".encode(),
        ]
    )
    return body, f"multipart/form-data; boundary={boundary}"


def main() -> int:
    email = f"smoke-{uuid.uuid4().hex[:10]}@example.com"
    print(f"1. register {email}")
    auth = call(
        "POST",
        "/auth/register",
        {"email": email, "password": "CorrectHorseBattery1", "name": "Smoke Test", "workspace_name": "Smoke"},
        expect=201,
    )
    tenant = auth["user"]["tenant"]["slug"]
    print(f"   workspace: {tenant}")

    print("2. upload the messy fixture")
    body, content_type = multipart(
        "file", "messy_sales.xlsx", FIXTURE.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    upload = call("POST", "/datasets/upload", raw=body, content_type=content_type, expect=201)
    dataset = upload["dataset"]
    detected = upload["detected_sheets"]
    print(f"   dataset {dataset['id']} status={dataset['status']}")
    for sheet in detected:
        print(f"   sheet {sheet['name']!r}: header_row={sheet['header_row']} rows={sheet['row_count']}")

    print("3. ingest")
    ingested = call(
        "POST",
        f"/datasets/{dataset['id']}/ingest",
        {"sheets": [{"sheet_name": s["name"], "header_row": s["header_row"]} for s in detected if not s["skipped"]]},
    )
    sheet = ingested["sheets"][0]
    columns = sheet["columns"]
    print(f"   {sheet['name']}: {sheet['row_count']} rows x {len(columns)} columns")
    for column in columns:
        print(f"     {column['key']:>6} {column['name']:<14} {column['data_type']:<9} {column['semantic_role']}")

    key_of = lambda role: next(c["key"] for c in columns if c["semantic_role"] == role)
    region = key_of("dimension")
    revenue = key_of("measure")
    orderdate = key_of("temporal")

    print("4. capabilities")
    caps = call("GET", f"/datasets/{dataset['id']}/sheets/{sheet['id']}/capabilities")
    enabled = [c["type"] for c in caps["chart_types"] if c["enabled"]]
    print(f"   enabled chart types: {', '.join(enabled)}")

    print("5. query: revenue by region")
    result = call(
        "POST",
        "/query",
        {
            "dataset_id": dataset["id"],
            "sheet_id": sheet["id"],
            "axes": {"x": {"key": region}, "y": [{"key": revenue, "agg": "sum"}]},
            "sort": {"by": {"key": revenue}, "dir": "desc"},
            "limit": 100,
        },
    )
    for row in result["rows"]:
        print(f"   {row['x']:<12} {row['y_0']}")

    print("6. query: raw values (for a scatter or histogram)")
    raw = call(
        "POST",
        "/query",
        {
            "dataset_id": dataset["id"],
            "sheet_id": sheet["id"],
            "axes": {"y": [{"key": revenue, "agg": "raw"}]},
            "limit": 100,
        },
    )
    print(f"   {raw['meta']['row_count']} raw rows, first={raw['rows'][0]['y_0']}")

    print("7. query: revenue over time")
    timeline = call(
        "POST",
        "/query",
        {
            "dataset_id": dataset["id"],
            "sheet_id": sheet["id"],
            "axes": {"x": {"key": orderdate}, "y": [{"key": revenue, "agg": "sum"}]},
            "time": {"grain": "month"},
            "limit": 100,
        },
    )
    print(f"   {timeline['meta']['row_count']} buckets, first={timeline['rows'][0]['x']}")

    print("8. create a dashboard with two widgets")
    dashboard = call(
        "POST",
        "/dashboards",
        {
            "version": 1,
            "title": "Smoke dashboard",
            "theme": {"palette": "brand", "mode": "light", "fontFamily": "Inter", "background": None},
            "globalFilters": [],
            "crossFilter": {"enabled": True, "filters": []},
            "widgets": [
                {
                    "id": "w_kpi",
                    "type": "kpi",
                    "title": "Total revenue",
                    "datasetId": dataset["id"],
                    "sheetId": sheet["id"],
                    "query": {
                        "dataset_id": dataset["id"],
                        "sheet_id": sheet["id"],
                        "axes": {"y": [{"key": revenue, "agg": "sum"}]},
                    },
                    "layout": {"x": 0, "y": 0, "w": 6, "h": 3},
                },
                {
                    "id": "w_bar",
                    "type": "bar",
                    "title": "Revenue by region",
                    "datasetId": dataset["id"],
                    "sheetId": sheet["id"],
                    "query": {
                        "dataset_id": dataset["id"],
                        "sheet_id": sheet["id"],
                        "axes": {"x": {"key": region}, "y": [{"key": revenue, "agg": "sum"}]},
                        "sort": {"by": {"key": revenue}, "dir": "desc"},
                    },
                    "layout": {"x": 6, "y": 0, "w": 12, "h": 6},
                },
            ],
            "layouts": {
                "lg": [
                    {"i": "w_kpi", "x": 0, "y": 0, "w": 6, "h": 3},
                    {"i": "w_bar", "x": 6, "y": 0, "w": 12, "h": 6},
                ]
            },
        },
        expect=201,
    )
    print(f"   dashboard {dashboard['id']} with {len(dashboard['config']['widgets'])} widgets")

    print("9. an invalid widget is refused")
    try:
        call(
            "POST",
            "/dashboards",
            {
                "version": 1,
                "title": "Broken",
                "widgets": [
                    {
                        "id": "w_bad",
                        "type": "bar",
                        "query": {
                            "dataset_id": dataset["id"],
                            "sheet_id": sheet["id"],
                            "axes": {"x": {"key": "nope"}, "y": [{"key": revenue, "agg": "sum"}]},
                        },
                    }
                ],
            },
            expect=422,
        )
        print("   refused as expected")
    except Failure as error:
        raise Failure(f"an invalid widget was accepted: {error}") from error

    print("10. another tenant cannot see the dataset")
    other = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    other_email = f"smoke-{uuid.uuid4().hex[:10]}@example.com"
    request = urllib.request.Request(
        f"{BASE}/auth/register",
        data=json.dumps(
            {"email": other_email, "password": "CorrectHorseBattery1", "name": "Other"}
        ).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with other.open(request) as response:
        response.read()

    try:
        other.open(f"{BASE}/datasets/{dataset['id']}")
        raise Failure("another tenant could read the dataset")
    except urllib.error.HTTPError as error:
        print(f"   refused with {error.code} (expected 404)")

    print("11. clean up")
    call("DELETE", f"/datasets/{dataset['id']}", expect=204)
    call("DELETE", f"/dashboards/{dashboard['id']}", expect=204)

    print("\nAll smoke checks passed.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Failure as error:
        print(f"\nFAILED: {error}")
        sys.exit(1)
