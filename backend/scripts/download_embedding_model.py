"""Tải model embedding vào cache Hugging Face. Chỉ chạy trong image/profile `embedding`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402


def main() -> int:
    from huggingface_hub import snapshot_download

    model = get_settings().embedding_model
    print(f"Tải {model} ...", flush=True)
    path = snapshot_download(repo_id=model)
    print(f"Hoàn tất: {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
