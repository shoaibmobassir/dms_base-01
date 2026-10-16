"""Tests for ingest job API endpoints."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.main import app

HEADERS = {"X-Member-Id": "MEM-00011"}  # a firm administrator: folder ingest needs integrations.manage
ROOT = Path(__file__).resolve().parents[1]


def test_ingest_job_create_and_status(tmp_path, monkeypatch) -> None:
    """A folder of filings becomes a job with one item per PDF. The folder is made here (the firm's real filings
    are not part of the repository), inside the roots the server is allowed to read."""
    from app.config import settings

    client = TestClient(app, headers={"X-Member-Id": "MEM-00011"})
    folder = tmp_path / "filings"
    folder.mkdir()
    for name in ("first.pdf", "second.pdf"):
        (folder / name).write_bytes(b"%PDF-1.4\n% test filing\n")
    manifest_file = tmp_path / "manifest.yaml"
    manifest_file.write_text((ROOT / "ingest" / "manifests" / "real_filings.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(settings, "ingest_allowed_roots", str(tmp_path))
    docs, manifest = str(folder), str(manifest_file)

    with patch("app.api.ingest_jobs.run_ingest_job") as mock_run:
        mock_run.return_value = {"processed": 0, "status": {"status": "completed"}}
        resp = client.post(
            "/api/documents/ingest/jobs",
            json={
                "source_root": docs,
                "manifest": manifest,
                "workers": 1,
                "run_immediately": False,
            },
            headers=HEADERS,
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["service"] == "documents"
    assert body["job_id"].startswith("JOB-")
    assert body["total_items"] == 2

    status_resp = client.get(f"/api/documents/ingest/jobs/{body['job_id']}", headers=HEADERS)
    assert status_resp.status_code == 200
    assert status_resp.json()["job_id"] == body["job_id"]


def test_ingest_job_invalid_source() -> None:
    client = TestClient(app, headers={"X-Member-Id": "MEM-00011"})
    resp = client.post(
        "/api/documents/ingest/jobs",
        json={
            "source_root": "/no/such/path",
            "manifest": str(ROOT / "ingest/manifests/real_filings.yaml"),
            "run_immediately": False,
        },
        headers=HEADERS,
    )
    assert resp.status_code == 400
