"""Run a live API E2E against the Docker stack using the real image-only OCR fixture."""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

BASE_URL = os.getenv("E2E_BASE_URL", "http://backend:8000/api/v1")
FIXTURE = Path("/data/storage/fixtures/real-ocr-vi-han-image-only.pdf")
REPORT = Path("/data/storage/fixtures/e2e-live-report.json")
TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}


def _require(response: httpx.Response) -> httpx.Response:
    if response.is_error:
        raise RuntimeError(f"{response.request.method} {response.request.url}: {response.text}")
    return response


def main() -> int:
    if not FIXTURE.exists():
        raise RuntimeError(f"Thiếu fixture OCR thật: {FIXTURE}")
    email = os.environ["BOOTSTRAP_ADMIN_EMAIL"]
    password = os.environ["BOOTSTRAP_ADMIN_PASSWORD"]
    timeline: list[dict[str, Any]] = []

    with httpx.Client(timeout=90) as client:
        health = _require(client.get(f"{BASE_URL}/health")).json()
        token = _require(
            client.post(f"{BASE_URL}/auth/login", json={"email": email, "password": password})
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        suffix = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        book = _require(
            client.post(
                f"{BASE_URL}/books",
                headers=headers,
                json={
                    "title": f"E2E OCR Việt Hán {suffix}",
                    "han_title": "黃帝內經測試",
                    "author": "Kiểm thử tự động",
                    "description": "PDF ảnh dùng để xác minh PP-OCRv5 local CPU",
                    "book_type": "CLASSICAL_MEDICINE",
                    "language": "vi-zh",
                    "publisher": "Local QA",
                    "publication_year": 2026,
                    "version_label": "image-only",
                },
            )
        ).json()
        book_id = book["id"]
        with FIXTURE.open("rb") as stream:
            upload = _require(
                client.post(
                    f"{BASE_URL}/books/{book_id}/upload",
                    headers=headers,
                    files={"file": (FIXTURE.name, stream, "application/pdf")},
                )
            ).json()
        process_job = _require(
            client.post(
                f"{BASE_URL}/books/{book_id}/process",
                headers=headers,
                json={"auto_pipeline": True},
            )
        ).json()

        deadline = time.monotonic() + 720
        last_signature: tuple[tuple[str, str, float], ...] | None = None
        jobs: list[dict[str, Any]] = []
        while time.monotonic() < deadline:
            jobs = [
                job
                for job in _require(client.get(f"{BASE_URL}/jobs", headers=headers)).json()
                if job["book_id"] == book_id
            ]
            signature = tuple(
                sorted((job["job_type"], job["status"], job["progress"]) for job in jobs)
            )
            if signature != last_signature:
                timeline.append(
                    {
                        "at": datetime.now(UTC).isoformat(),
                        "jobs": [
                            {
                                "type": job["job_type"],
                                "status": job["status"],
                                "progress": job["progress"],
                                "current_item": job["current_item"],
                                "total_items": job["total_items"],
                            }
                            for job in jobs
                        ],
                    }
                )
                print(json.dumps(timeline[-1], ensure_ascii=False), flush=True)
                last_signature = signature
            by_type = {job["job_type"]: job for job in jobs}
            failed = {
                kind: job.get("safe_error")
                for kind, job in by_type.items()
                if job["status"] in {"FAILED", "CANCELLED"}
            }
            if failed:
                raise RuntimeError(f"Auto-pipeline dừng sớm: {failed}")
            required = {"PROCESS", "OCR", "CHUNK"}
            if required.issubset(by_type) and all(
                by_type[k]["status"] in TERMINAL for k in required
            ):
                break
            time.sleep(2)
        else:
            raise RuntimeError("Auto-pipeline PROCESS→OCR→CHUNK không hoàn tất trong 12 phút")

        by_type = {job["job_type"]: job for job in jobs}
        failures = {
            kind: by_type[kind].get("safe_error")
            for kind in ("PROCESS", "OCR", "CHUNK")
            if by_type[kind]["status"] != "COMPLETED"
        }
        if failures:
            raise RuntimeError(f"Auto-pipeline lỗi: {failures}")

        pages = _require(client.get(f"{BASE_URL}/books/{book_id}/pages", headers=headers)).json()
        if len(pages) != 1 or not pages[0].get("image_path"):
            raise RuntimeError(f"PDF preview/page analysis không hợp lệ: {pages}")
        page_id = pages[0]["id"]
        lines = _require(client.get(f"{BASE_URL}/pages/{page_id}/ocr", headers=headers)).json()
        if not lines or any(len(line["polygon"]) < 4 for line in lines):
            raise RuntimeError("OCR thật không trả text/bounding box hợp lệ")
        qa = _require(client.get(f"{BASE_URL}/pages/{page_id}/qa", headers=headers)).json()
        summary = _require(
            client.get(f"{BASE_URL}/books/{book_id}/summary", headers=headers)
        ).json()
        export_txt = _require(
            client.get(
                f"{BASE_URL}/books/{book_id}/export",
                headers=headers,
                params={"format": "txt", "mode": "raw"},
            )
        )
        export_json = _require(
            client.get(
                f"{BASE_URL}/books/{book_id}/export",
                headers=headers,
                params={"format": "json", "mode": "all"},
            )
        ).json()
        exported_text = export_txt.content.decode("utf-8-sig")
        if not exported_text.strip() or not export_json.get("lines"):
            raise RuntimeError("Export TXT/JSON không chứa nội dung OCR")

        report = {
            "passed": True,
            "health": health,
            "book": book,
            "upload": upload,
            "process_job_id": process_job["id"],
            "timeline": timeline,
            "jobs": jobs,
            "summary": summary,
            "page": pages[0],
            "ocr_lines": lines,
            "qa": qa,
            "export_txt_preview": exported_text[:1000],
            "export_json_line_count": len(export_json["lines"]),
        }
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
