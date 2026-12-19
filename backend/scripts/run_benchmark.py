"""Chấm OCR đã lưu so với bộ Ground Truth đã khóa và lưu metric vào PostgreSQL.

Ví dụ:
    docker compose --profile core run --rm backend python scripts/run_benchmark.py <dataset_id>
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.database.session import SessionLocal, engine  # noqa: E402
from app.models.entities import BenchmarkMetric  # noqa: E402
from app.services.benchmark_runner import (  # noqa: E402
    BenchmarkPreconditionError,
    run_ocr_benchmark,
)


async def run(dataset_id: UUID, split: str, note: str | None) -> int:
    async with SessionLocal() as session:
        try:
            benchmark = await run_ocr_benchmark(session, dataset_id, split, note)
        except (LookupError, BenchmarkPreconditionError) as exc:
            print(f"Lỗi: {exc}", file=sys.stderr)
            return 2
        await session.commit()
        summary = (
            await session.scalars(
                select(BenchmarkMetric).where(
                    BenchmarkMetric.run_id == benchmark.id, BenchmarkMetric.aggregation == "MEAN"
                )
            )
        ).all()
        print(
            json.dumps(
                {
                    "run_id": str(benchmark.id),
                    "model_name": benchmark.model_name,
                    "summary": [
                        {
                            "metric": item.metric_name,
                            "value": item.metric_value,
                            "dimensions": item.dimensions,
                        }
                        for item in summary
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    await engine.dispose()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset_id", type=UUID)
    parser.add_argument("--split", choices=["EVALUATION", "CALIBRATION"], default="EVALUATION")
    parser.add_argument("--note")
    args = parser.parse_args()
    return asyncio.run(run(args.dataset_id, args.split, args.note))


if __name__ == "__main__":
    raise SystemExit(main())
