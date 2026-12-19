from typing import Any
from uuid import UUID

from qdrant_client import QdrantClient, models

from app.providers.embedding.base import HybridEmbedding
from app.providers.vector.base import VectorStore


class QdrantVectorStore(VectorStore):
    def __init__(self, url: str, collection: str) -> None:
        self.client = QdrantClient(url=url)
        self.collection = collection

    def ensure_collection(self, dimension: int) -> None:
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config={
                    "dense": models.VectorParams(
                        size=dimension, distance=models.Distance.COSINE, on_disk=True
                    )
                },
                sparse_vectors_config={
                    "sparse": models.SparseVectorParams(
                        index=models.SparseIndexParams(on_disk=True)
                    )
                },
                on_disk_payload=True,
            )
        for field in (
            "book_id",
            "edition_id",
            "chapter_id",
            "content_type",
            "language",
            "review_status",
            "index_status",
            "has_ocr_issues",
            "has_critical_issues",
            "content_version",
            "embedding_version",
        ):
            self.client.create_payload_index(
                self.collection,
                field,
                field_schema=(
                    models.PayloadSchemaType.INTEGER
                    if field == "content_version"
                    else models.PayloadSchemaType.BOOL
                    if field in {"has_ocr_issues", "has_critical_issues"}
                    else models.PayloadSchemaType.KEYWORD
                ),
            )

    def upsert(self, point_id: UUID, embedding: HybridEmbedding, payload: dict[str, Any]) -> None:
        self.client.upsert(
            self.collection,
            [
                models.PointStruct(
                    id=str(point_id),
                    vector={
                        "dense": embedding.dense,
                        "sparse": models.SparseVector(
                            indices=embedding.sparse_indices, values=embedding.sparse_values
                        ),
                    },
                    payload=payload,
                )
            ],
            wait=True,
        )

    def update_payload(self, point_id: UUID, payload: dict[str, Any]) -> None:
        self.client.set_payload(
            collection_name=self.collection,
            payload=payload,
            points=[str(point_id)],
            wait=True,
        )

    def hybrid_search(
        self, embedding: HybridEmbedding, limit: int, filters: dict[str, Any]
    ) -> list[tuple[UUID, float, dict[str, Any]]]:
        conditions = []
        for key, value in filters.items():
            match = (
                models.MatchAny(any=value)
                if isinstance(value, list)
                else models.MatchValue(value=value)
            )
            conditions.append(models.FieldCondition(key=key, match=match))
        result = self.client.query_points(
            self.collection,
            prefetch=[
                models.Prefetch(query=embedding.dense, using="dense", limit=max(limit * 4, 20)),
                models.Prefetch(
                    query=models.SparseVector(
                        indices=embedding.sparse_indices, values=embedding.sparse_values
                    ),
                    using="sparse",
                    limit=max(limit * 4, 20),
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=models.Filter(must=conditions) if conditions else None,
            limit=limit,
            with_payload=True,
        )
        return [
            (UUID(str(point.id)), float(point.score), dict(point.payload or {}))
            for point in result.points
        ]
