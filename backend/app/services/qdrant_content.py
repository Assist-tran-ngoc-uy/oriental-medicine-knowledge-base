"""Publish text for opted-in books using Qdrant payload operations only."""

import asyncio
from uuid import UUID

from qdrant_client import models
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Chunk, IndexStatus
from app.providers.vector.qdrant import QdrantVectorStore

CONTENT_PAYLOAD_FLAG = "publish_qdrant_content"


def content_update_for_point(
    point: models.Record, chunk: Chunk
) -> models.SetPayloadOperation | None:
    payload = point.payload or {}
    if (
        str(point.id) != str(chunk.id)
        or payload.get("book_id") != str(chunk.book_id)
        or payload.get("content_hash") != chunk.content_hash
        or payload.get("content_version") != chunk.content_version
        or payload.get("index_status") != IndexStatus.INDEXED.value
        or chunk.index_status != IndexStatus.INDEXED.value
        or payload.get("content") is not None
    ):
        return None
    # Check the snapshot again at write time in case embedding replaced this point.
    return models.SetPayloadOperation(
        set_payload=models.SetPayload(
            payload={"content": chunk.content},
            filter=models.Filter(
                must=[
                    models.HasIdCondition(has_id=[str(chunk.id)]),
                    models.FieldCondition(
                        key="book_id", match=models.MatchValue(value=str(chunk.book_id))
                    ),
                    models.FieldCondition(
                        key="content_hash", match=models.MatchValue(value=chunk.content_hash)
                    ),
                    models.FieldCondition(
                        key="content_version", match=models.MatchValue(value=chunk.content_version)
                    ),
                    models.FieldCondition(
                        key="index_status", match=models.MatchValue(value=IndexStatus.INDEXED.value)
                    ),
                    models.IsEmptyCondition(is_empty=models.PayloadField(key="content")),
                ]
            ),
        )
    )


async def publish_missing_content(
    session: AsyncSession, store: QdrantVectorStore, book_id: UUID
) -> int:
    point_filter = models.Filter(
        must=[
            models.FieldCondition(key="book_id", match=models.MatchValue(value=str(book_id))),
            models.FieldCondition(
                key="index_status", match=models.MatchValue(value=IndexStatus.INDEXED.value)
            ),
            models.IsEmptyCondition(is_empty=models.PayloadField(key="content")),
        ]
    )
    offset: models.ExtendedPointId | None = None
    submitted = 0
    while True:
        points, offset = await asyncio.to_thread(
            store.client.scroll,
            store.collection,
            scroll_filter=point_filter,
            offset=offset,
            limit=64,
            with_payload=["book_id", "content_hash", "content_version", "index_status", "content"],
            with_vectors=False,
        )
        ids = []
        for point in points:
            try:
                ids.append(UUID(str(point.id)))
            except ValueError:
                continue
        chunks = (
            {
                str(chunk.id): chunk
                for chunk in await session.scalars(
                    select(Chunk).where(
                        Chunk.id.in_(ids),
                        Chunk.book_id == book_id,
                        Chunk.index_status == IndexStatus.INDEXED.value,
                    )
                )
            }
            if ids
            else {}
        )
        operations = [
            update
            for point in points
            if (chunk := chunks.get(str(point.id))) is not None
            if (update := content_update_for_point(point, chunk)) is not None
        ]
        if operations:
            await asyncio.to_thread(
                store.client.batch_update_points, store.collection, operations, wait=True
            )
            submitted += len(operations)
        if offset is None:
            return submitted
