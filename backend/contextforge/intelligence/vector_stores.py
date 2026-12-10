"""Pluggable vector store adapters: ChromaDB, Qdrant, and InMemory."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Sequence

from contextforge.intelligence.embeddings import cosine_similarity
from contextforge.intelligence.models import VectorDocument, VectorSearchHit


def _doc_key(session_id: str, branch_name: str, logical_node_id: str) -> str:
    return f"{session_id}::{branch_name}::{logical_node_id}"


class InMemoryVectorStoreAdapter:
    """Pure-Python vector store adapter for fast unit tests."""

    def __init__(self) -> None:
        self._docs: dict[str, VectorDocument] = {}

    async def upsert(self, items: Sequence[VectorDocument]) -> None:
        for item in items:
            self._docs[_doc_key(item.session_id, item.branch_name, item.logical_node_id)] = item

    async def delete(
        self,
        session_id: str,
        branch_name: str,
        logical_node_ids: Sequence[str],
    ) -> None:
        for nid in logical_node_ids:
            self._docs.pop(_doc_key(session_id, branch_name, nid), None)

    async def query(
        self,
        session_id: str,
        branch_name: str,
        query_vector: Sequence[float],
        top_k: int,
        *,
        allowed_node_ids: set[str] | None = None,
    ) -> list[VectorSearchHit]:
        hits: list[VectorSearchHit] = []
        for doc in self._docs.values():
            if doc.session_id != session_id or doc.branch_name != branch_name:
                continue
            if allowed_node_ids is not None and doc.logical_node_id not in allowed_node_ids:
                continue
            sim = max(0.0, cosine_similarity(query_vector, doc.embedding))
            hits.append(
                VectorSearchHit(
                    logical_node_id=doc.logical_node_id,
                    score=round(sim, 6),
                    metadata=doc.metadata,
                )
            )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]


class ChromaVectorStoreAdapter:
    """Pluggable ChromaDB vector store adapter with subtree-isolated metadata filtering."""

    def __init__(
        self,
        *,
        collection_name: str = "contextforge_nodes",
        persist_directory: str | None = None,
    ) -> None:
        import chromadb

        if persist_directory:
            self._client = chromadb.PersistentClient(path=persist_directory)
        else:
            self._client = chromadb.EphemeralClient()
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    async def upsert(self, items: Sequence[VectorDocument]) -> None:
        if not items:
            return
        ids = [_doc_key(i.session_id, i.branch_name, i.logical_node_id) for i in items]
        embeddings = [list(i.embedding) for i in items]
        documents = [i.text for i in items]
        metadatas = [
            {
                "session_id": i.session_id,
                "branch_name": i.branch_name,
                "logical_node_id": i.logical_node_id,
                **{k: str(v) for k, v in i.metadata.items()},
            }
            for i in items
        ]
        await asyncio.to_thread(
            self._collection.upsert,
            ids=ids,
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas,
        )

    async def delete(
        self,
        session_id: str,
        branch_name: str,
        logical_node_ids: Sequence[str],
    ) -> None:
        if not logical_node_ids:
            return
        ids = [_doc_key(session_id, branch_name, nid) for nid in logical_node_ids]
        await asyncio.to_thread(self._collection.delete, ids=ids)

    async def query(
        self,
        session_id: str,
        branch_name: str,
        query_vector: Sequence[float],
        top_k: int,
        *,
        allowed_node_ids: set[str] | None = None,
    ) -> list[VectorSearchHit]:
        if allowed_node_ids is not None and not allowed_node_ids:
            return []

        where_clauses: list[dict] = [
            {"session_id": {"$eq": session_id}},
            {"branch_name": {"$eq": branch_name}},
        ]
        if allowed_node_ids is not None:
            where_clauses.append({"logical_node_id": {"$in": sorted(allowed_node_ids)}})
        where_filter = {"$and": where_clauses}

        count = await asyncio.to_thread(self._collection.count)
        if count == 0:
            return []

        n_results = min(max(1, top_k), count)
        res = await asyncio.to_thread(
            self._collection.query,
            query_embeddings=[list(query_vector)],
            n_results=n_results,
            where=where_filter,
        )
        metadatas = (res.get("metadatas") or [[]])[0]
        distances = (res.get("distances") or [[]])[0]

        hits: list[VectorSearchHit] = []
        for meta, dist in zip(metadatas, distances):
            nid = str(meta.get("logical_node_id", ""))
            if allowed_node_ids is not None and nid not in allowed_node_ids:
                continue
            # Chroma cosine distance = 1 - cosine_similarity
            sim = max(0.0, min(1.0, 1.0 - float(dist)))
            hits.append(
                VectorSearchHit(
                    logical_node_id=nid,
                    score=round(sim, 6),
                    metadata=dict(meta),
                )
            )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]


class QdrantVectorStoreAdapter:
    """Pluggable Qdrant vector store adapter (:memory:, local path, or remote URL)."""

    def __init__(
        self,
        *,
        vector_size: int,
        collection_name: str = "contextforge_nodes",
        location: str = ":memory:",
        url: str | None = None,
    ) -> None:
        from qdrant_client import QdrantClient
        from qdrant_client.models import Distance, VectorParams

        self._collection_name = collection_name
        if url:
            self._client = QdrantClient(url=url)
        else:
            self._client = QdrantClient(location=location)

        if not self._client.collection_exists(collection_name):
            self._client.create_collection(
                collection_name=collection_name,
                vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
            )

    def _point_id(self, session_id: str, branch_name: str, logical_node_id: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, _doc_key(session_id, branch_name, logical_node_id)))

    async def upsert(self, items: Sequence[VectorDocument]) -> None:
        if not items:
            return
        from qdrant_client.models import PointStruct

        points = [
            PointStruct(
                id=self._point_id(i.session_id, i.branch_name, i.logical_node_id),
                vector=list(i.embedding),
                payload={
                    "session_id": i.session_id,
                    "branch_name": i.branch_name,
                    "logical_node_id": i.logical_node_id,
                    "text": i.text,
                    **i.metadata,
                },
            )
            for i in items
        ]
        await asyncio.to_thread(
            self._client.upsert,
            collection_name=self._collection_name,
            points=points,
        )

    async def delete(
        self,
        session_id: str,
        branch_name: str,
        logical_node_ids: Sequence[str],
    ) -> None:
        if not logical_node_ids:
            return
        from qdrant_client.models import PointIdsList

        pids = [self._point_id(session_id, branch_name, nid) for nid in logical_node_ids]
        await asyncio.to_thread(
            self._client.delete,
            collection_name=self._collection_name,
            points_selector=PointIdsList(points=pids),
        )

    async def query(
        self,
        session_id: str,
        branch_name: str,
        query_vector: Sequence[float],
        top_k: int,
        *,
        allowed_node_ids: set[str] | None = None,
    ) -> list[VectorSearchHit]:
        if allowed_node_ids is not None and not allowed_node_ids:
            return []
        from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue

        must_conds = [
            FieldCondition(key="session_id", match=MatchValue(value=session_id)),
            FieldCondition(key="branch_name", match=MatchValue(value=branch_name)),
        ]
        if allowed_node_ids is not None:
            must_conds.append(
                FieldCondition(
                    key="logical_node_id",
                    match=MatchAny(any=sorted(allowed_node_ids)),
                )
            )

        res = await asyncio.to_thread(
            self._client.query_points,
            collection_name=self._collection_name,
            query=list(query_vector),
            query_filter=Filter(must=must_conds),
            limit=max(1, top_k),
        )
        hits: list[VectorSearchHit] = []
        for pt in res.points:
            payload = pt.payload or {}
            nid = str(payload.get("logical_node_id", ""))
            if allowed_node_ids is not None and nid not in allowed_node_ids:
                continue
            hits.append(
                VectorSearchHit(
                    logical_node_id=nid,
                    score=round(max(0.0, float(pt.score)), 6),
                    metadata=dict(payload),
                )
            )
        return hits
