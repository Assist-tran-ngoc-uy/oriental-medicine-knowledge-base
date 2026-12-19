import asyncio
import os
from uuid import UUID, uuid4

os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["STORAGE_ROOT"] = "./.test-storage"
os.environ["BOOTSTRAP_ADMIN_EMAIL"] = "admin@test.local"
os.environ["BOOTSTRAP_ADMIN_PASSWORD"] = "test-password-123"  # noqa: S105

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.database.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models.entities import (  # noqa: E402
    BookEdition,
    BookFile,
    DocumentPage,
    OCRLine,
    ReviewStatus,
)

ADMIN_CREDENTIALS = {"email": "admin@test.local", "password": "test-password-123"}


def _login(client: TestClient, email: str, password: str) -> dict[str, object]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return response.json()


def _auth(token: object) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_user(
    client: TestClient, admin_token: object, email: str, role: str
) -> dict[str, object]:
    response = client.post(
        "/api/v1/users",
        json={"email": email, "password": "strong-password-123", "role": role},
        headers=_auth(admin_token),
    )
    assert response.status_code == 201
    return response.json()


def test_rbac_refresh_rotation_and_logout() -> None:
    suffix = uuid4().hex[:8]
    email = f"viewer-{suffix}@test.local"
    with TestClient(app) as client:
        admin = _login(client, **ADMIN_CREDENTIALS)
        _create_user(client, admin["access_token"], email, "viewer")
        viewer = _login(client, email, "strong-password-123")

        assert client.get("/api/v1/books", headers=_auth(viewer["access_token"])).status_code == 200
        denied = client.post(
            "/api/v1/books",
            json={"title": "Viewer không được tạo"},
            headers=_auth(viewer["access_token"]),
        )
        assert denied.status_code == 403
        assert denied.json()["detail"] == "Thiếu quyền: books:write"

        assert (
            client.get("/api/v1/books", headers=_auth(viewer["refresh_token"])).status_code == 401
        )
        assert (
            client.post(
                "/api/v1/auth/refresh", json={"refresh_token": viewer["access_token"]}
            ).status_code
            == 401
        )

        rotated = client.post(
            "/api/v1/auth/refresh", json={"refresh_token": viewer["refresh_token"]}
        )
        assert rotated.status_code == 200
        assert client.get("/api/v1/books", headers=_auth(viewer["access_token"])).status_code == 401
        assert (
            client.post(
                "/api/v1/auth/refresh", json={"refresh_token": viewer["refresh_token"]}
            ).status_code
            == 401
        )

        current = rotated.json()
        assert (
            client.post("/api/v1/auth/logout", headers=_auth(current["access_token"])).status_code
            == 204
        )
        assert (
            client.get("/api/v1/books", headers=_auth(current["access_token"])).status_code == 401
        )


async def _seed_review_line(edition_id: UUID) -> UUID:
    marker = uuid4().hex
    async with SessionLocal() as session:
        source = BookFile(
            edition_id=edition_id,
            original_name=f"review-{marker}.pdf",
            storage_path=f"review/{marker}.pdf",
            mime_type="application/pdf",
            size_bytes=1,
            sha256=marker.ljust(64, "0"),
        )
        session.add(source)
        await session.flush()
        page = DocumentPage(file_id=source.id, page_number=1)
        session.add(page)
        await session.flush()
        line = OCRLine(
            page_id=page.id,
            line_index=0,
            raw_text="黃帝內經",
            normalized_text="黃帝內經",
            confidence=0.91,
            polygon=[[0, 0], [100, 0], [100, 20], [0, 20]],
            language="zh-Hant",
            ocr_model="fixture",
            ocr_model_version="1",
            review_status=ReviewStatus.NEEDS_REVIEW,
            reading_order=0,
        )
        session.add(line)
        await session.commit()
        return line.id


def test_two_distinct_reviewers_are_required() -> None:
    suffix = uuid4().hex[:8]
    first_email = f"reviewer-a-{suffix}@test.local"
    second_email = f"reviewer-b-{suffix}@test.local"
    editor_email = f"editor-{suffix}@test.local"
    with TestClient(app) as client:
        admin = _login(client, **ADMIN_CREDENTIALS)
        for email, role in (
            (first_email, "reviewer"),
            (second_email, "reviewer"),
            (editor_email, "editor"),
        ):
            _create_user(client, admin["access_token"], email, role)
        book = client.post(
            "/api/v1/books",
            json={"title": f"Sách duyệt {suffix}"},
            headers=_auth(admin["access_token"]),
        ).json()

        async def edition_id() -> UUID:
            async with SessionLocal() as session:
                value = await session.scalar(
                    select(BookEdition.id).where(BookEdition.book_id == UUID(book["id"]))
                )
                assert value is not None
                return value

        line_id = asyncio.run(_seed_review_line(asyncio.run(edition_id())))
        editor = _login(client, editor_email, "strong-password-123")
        editor_denied = client.patch(
            f"/api/v1/ocr-lines/{line_id}",
            json={
                "corrected_text": "Hoàng Đế Nội Kinh",
                "version": 1,
                "review_status": "NEEDS_SECOND_REVIEW",
            },
            headers=_auth(editor["access_token"]),
        )
        assert editor_denied.status_code == 403

        first = _login(client, first_email, "strong-password-123")
        first_review = client.patch(
            f"/api/v1/ocr-lines/{line_id}",
            json={
                "corrected_text": "Hoàng Đế Nội Kinh",
                "version": 1,
                "review_status": "NEEDS_SECOND_REVIEW",
            },
            headers=_auth(first["access_token"]),
        )
        assert first_review.status_code == 200
        assert first_review.json()["version"] == 2

        same_reviewer = client.patch(
            f"/api/v1/ocr-lines/{line_id}",
            json={
                "corrected_text": "Hoàng Đế Nội Kinh",
                "version": 2,
                "review_status": "VERIFIED",
            },
            headers=_auth(first["access_token"]),
        )
        assert same_reviewer.status_code == 409

        second = _login(client, second_email, "strong-password-123")
        verified = client.patch(
            f"/api/v1/ocr-lines/{line_id}",
            json={
                "corrected_text": "Hoàng Đế Nội Kinh",
                "version": 2,
                "review_status": "VERIFIED",
                "verify_critical_fields": True,
            },
            headers=_auth(second["access_token"]),
        )
        assert verified.status_code == 200
        assert verified.json()["review_status"] == "VERIFIED"
