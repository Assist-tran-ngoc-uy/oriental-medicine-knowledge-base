import os
from uuid import UUID

os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["STORAGE_ROOT"] = "./.test-storage"
os.environ["BOOTSTRAP_ADMIN_EMAIL"] = "admin@test.local"
os.environ["BOOTSTRAP_ADMIN_PASSWORD"] = "test-password-123"  # noqa: S105

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def test_health_login_and_book_crud() -> None:
    with TestClient(app) as client:
        assert client.get("/api/v1/health").json() == {"status": "ok"}
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@test.local", "password": "test-password-123"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        created = client.post(
            "/api/v1/books",
            json={"title": "Hoàng Đế Nội Kinh", "book_type": "CLASSICAL_MEDICINE"},
            headers=headers,
        )
        assert created.status_code == 201
        books = client.get("/api/v1/books", headers=headers)
        assert books.status_code == 200
        assert books.json()["total"] == 1


def test_upload_rejects_fake_pdf() -> None:
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@test.local", "password": "test-password-123"},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        book = client.post("/api/v1/books", json={"title": "Sách thử"}, headers=headers).json()
        result = client.post(
            f"/api/v1/books/{book['id']}/upload",
            files={"file": ("bad.pdf", b"not-a-pdf", "application/pdf")},
            headers=headers,
        )
        assert result.status_code == 422


def test_identical_process_requests_share_active_job(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[UUID] = []

    def dispatch(job_type: str, job_id: UUID) -> str:
        assert job_type == "PROCESS"
        sent.append(job_id)
        return str(job_id)

    monkeypatch.setattr("app.api.v1.routes.dispatch_job", dispatch)
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@test.local", "password": "test-password-123"},
        ).raise_for_status()
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        book = client.post(
            "/api/v1/books", json={"title": "Sách thử trùng job"}, headers=headers
        ).raise_for_status().json()
        url = f"/api/v1/books/{book['id']}/process"
        first = client.post(url, json={}, headers=headers).raise_for_status().json()
        second = client.post(url, json={"auto_pipeline": True}, headers=headers)
        ranged = client.post(url, json={"page_start": 2}, headers=headers)
        assert second.raise_for_status().json()["id"] == first["id"]
        assert ranged.raise_for_status().json()["id"] != first["id"]
    assert len(sent) == 2


def test_quality_metrics_unavailable_without_benchmark() -> None:
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@test.local", "password": "test-password-123"},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        metrics = client.get("/api/v1/quality/metrics", headers=headers).json()
        assert metrics["available"] is False
        exported = client.get("/api/v1/terminology/export?format=csv", headers=headers)
        assert exported.status_code == 200
        assert exported.text.lstrip("\ufeff").startswith("canonical_name,hanzi")
        bad = client.post(
            "/api/v1/terminology/import",
            files={"file": ("terms.txt", b"x", "text/plain")},
            headers=headers,
        )
        assert bad.status_code == 422
