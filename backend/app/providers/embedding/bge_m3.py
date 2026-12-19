from typing import Any

from app.providers.embedding.base import EmbeddingProvider, HybridEmbedding


class BGEM3EmbeddingProvider(EmbeddingProvider):
    def __init__(self, model_name: str = "BAAI/bge-m3", batch_size: int = 2) -> None:
        from FlagEmbedding import BGEM3FlagModel

        self.model_name = model_name
        self.batch_size = batch_size
        self._model = BGEM3FlagModel(model_name, use_fp16=False, device="cpu")

    @property
    def dimension(self) -> int:
        return 1024

    def encode(self, texts: list[str]) -> list[HybridEmbedding]:
        output: dict[str, Any] = self._model.encode(
            texts,
            batch_size=self.batch_size,
            max_length=8192,
            return_dense=True,
            return_sparse=True,
            return_colbert_vecs=False,
        )
        dense_vectors = output["dense_vecs"]
        lexical_weights = output["lexical_weights"]
        results: list[HybridEmbedding] = []
        for dense, weights in zip(dense_vectors, lexical_weights, strict=True):
            pairs = sorted((int(index), float(value)) for index, value in weights.items())
            results.append(
                HybridEmbedding(
                    dense=[float(value) for value in dense],
                    sparse_indices=[index for index, _ in pairs],
                    sparse_values=[value for _, value in pairs],
                )
            )
        return results
