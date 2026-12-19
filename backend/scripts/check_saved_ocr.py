"""Check the saved test book through the running API after restart."""

import io
import json
import os
import sys
import time
from pathlib import Path

import httpx
from PIL import Image


def main() -> None:
    report = json.loads(
        Path("/data/storage/fixtures/e2e-live-report.json").read_text(encoding="utf-8")
    )
    book_id = report["book"]["id"]
    page_id = report["page"]["id"]
    with httpx.Client(base_url="http://backend:8000/api/v1", timeout=130) as client:
        token = client.post(
            "auth/login",
            json={
                "email": os.environ["BOOTSTRAP_ADMIN_EMAIL"],
                "password": os.environ["BOOTSTRAP_ADMIN_PASSWORD"],
            },
        ).raise_for_status().json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"

        lines = client.get(f"pages/{page_id}/ocr").raise_for_status().json()
        image = client.get(f"pages/{page_id}/image").raise_for_status()
        with Image.open(io.BytesIO(image.content)) as preview:
            width, height = preview.size
        assert lines and all(
            0 <= x <= width and 0 <= y <= height
            for line in lines
            for x, y in line["polygon"]
        )
        print(f"Saved preview: {width} x {height}, with {len(lines)} OCR lines.", flush=True)

        if "--rechunk" in sys.argv:
            job = client.post(
                f"books/{book_id}/chunk", json={"auto_pipeline": True}
            ).raise_for_status().json()
            print(f"Scheduled CHUNK repair for fixture: {job['id']}", flush=True)
            deadline = time.monotonic() + 240
            while time.monotonic() < deadline:
                job = client.get(f"jobs/{job['id']}").raise_for_status().json()
                if job["status"] == "FAILED":
                    raise RuntimeError(job["safe_error"])
                chunks = client.get(f"books/{book_id}/chunks").raise_for_status().json()
                if chunks and all(chunk["index_status"] == "INDEXED" for chunk in chunks):
                    break
                time.sleep(3)

        chunks = client.get(f"books/{book_id}/chunks").raise_for_status().json()
        print(
            [(chunk["id"], chunk["index_status"], chunk["review_status"]) for chunk in chunks],
            flush=True,
        )
        assert chunks and all(chunk["index_status"] == "INDEXED" for chunk in chunks)
        assert any(chunk["review_status"] != "VERIFIED" for chunk in chunks)
        for mode in ("quality", "standard", "research"):
            results = client.post(
                "search/hybrid",
                json={"query": "黃帝內經", "book_id": book_id, "mode": mode, "limit": 5},
            ).raise_for_status().json()
            print(f"{mode}: {len(results)} hits", flush=True)
            if mode == "quality":
                assert not results
            if mode == "research":
                assert results and any(hit["warning"] for hit in results)


if __name__ == "__main__":
    main()
