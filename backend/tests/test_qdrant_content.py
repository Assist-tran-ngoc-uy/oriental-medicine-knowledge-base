from uuid import uuid4

from qdrant_client import models

from app.models.entities import Chunk, IndexStatus
from app.services.qdrant_content import content_update_for_point


def test_qdrant_content_update_only_writes_matching_snapshot_text() -> None:
    chunk = Chunk(
        id=uuid4(),
        book_id=uuid4(),
        content="Bản OCR chưa duyệt\n黃帝內經",
        content_hash="a" * 64,
        content_version=2,
        index_status=IndexStatus.INDEXED.value,
    )
    payload = {
        "book_id": str(chunk.book_id),
        "content_hash": chunk.content_hash,
        "content_version": 2,
        "index_status": "INDEXED",
    }
    point = models.Record(id=str(chunk.id), payload=payload)
    operation = content_update_for_point(point, chunk)
    assert operation is not None
    update = operation.set_payload
    assert update.payload == {"content": chunk.content}
    assert update.filter is not None
    assert models.HasIdCondition(has_id=[str(chunk.id)]) in (update.filter.must or [])
    assert models.IsEmptyCondition(is_empty=models.PayloadField(key="content")) in (
        update.filter.must or []
    )
    assert (
        content_update_for_point(
            models.Record(id=str(chunk.id), payload={**payload, "content_version": 1}), chunk
        )
        is None
    )
    assert (
        content_update_for_point(
            models.Record(id=str(chunk.id), payload={**payload, "book_id": str(uuid4())}), chunk
        )
        is None
    )
    assert (
        content_update_for_point(
            models.Record(id=str(chunk.id), payload={**payload, "content": chunk.content}), chunk
        )
        is None
    )
