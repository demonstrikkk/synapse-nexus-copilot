"""Retrieval over past council runs.

Two paths, same interface: embedding cosine when the SIE index is available,
token overlap otherwise. The retriever never invents a memory; it returns rows
that were actually written by a previous run.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from ..intelligence.semantic import SemanticIndex
from . import memory


class Retriever:
    def __init__(self, semantic: Optional[SemanticIndex] = None) -> None:
        self.semantic = semantic

    @property
    def vector_enabled(self) -> bool:
        return bool(self.semantic and self.semantic.enabled)

    def embed(self, text: str) -> Optional[Sequence[float]]:
        if not self.vector_enabled or not text.strip():
            return None
        try:
            vectors = self.semantic.embed([text])  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001 - retrieval must never break a run
            return None
        return vectors[0] if vectors else None

    def retrieve(self, query: str, *, limit: int = 5) -> List[Dict[str, Any]]:
        vector = self.embed(query)
        hits = memory.search_memory(query, query_vector=vector, limit=limit)
        for hit in hits:
            hit["vector"] = bool(vector)
        return hits

    def remember(
        self,
        *,
        run_id: str,
        query: str,
        headline: str,
        text: str,
        kind: str = "EPISODIC",
    ) -> str:
        vector = self.embed(f"{query}\n{headline}\n{text}")
        return memory.add_memory(
            run_id=run_id,
            kind=kind,
            query=query,
            headline=headline,
            text=text,
            vector=vector,
        )
