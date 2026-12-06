import uuid
from functools import lru_cache

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchAny,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)

from finrag_core.config import get_settings
from finrag_core.schemas import Chunk, RetrievedChunk
from finrag_core.vectorstore.base import SearchFilters

_INDEXED_FIELDS = {
    "ticker": PayloadSchemaType.KEYWORD,
    "form_type": PayloadSchemaType.KEYWORD,
    "fiscal_year": PayloadSchemaType.INTEGER,
    "fiscal_period": PayloadSchemaType.KEYWORD,
    "source_doc_id": PayloadSchemaType.KEYWORD,
}


def _point_id(chunk_id: str) -> str:
    # Qdrant ids must be UUID/int; deterministic so re-ingest overwrites.
    return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_id))


class QdrantVectorStore:
    def __init__(self, url: str, collection: str, dim: int):
        self.client = QdrantClient(url=url)
        self.collection = collection
        self.dim = dim

    def ensure_collection(self) -> None:
        if self.client.collection_exists(self.collection):
            return
        self.client.create_collection(
            collection_name=self.collection,
            vectors_config=VectorParams(size=self.dim, distance=Distance.COSINE),
        )
        for field, schema in _INDEXED_FIELDS.items():
            self.client.create_payload_index(self.collection, field, field_schema=schema)

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        points = [
            PointStruct(id=_point_id(c.chunk_id), vector=v, payload=c.payload())
            for c, v in zip(chunks, vectors, strict=True)
        ]
        self.client.upsert(collection_name=self.collection, points=points)

    def delete_document(self, source_doc_id: str) -> None:
        self.client.delete(
            collection_name=self.collection,
            points_selector=FilterSelector(
                filter=Filter(
                    must=[
                        FieldCondition(key="source_doc_id", match=MatchValue(value=source_doc_id))
                    ]
                )
            ),
        )

    def search(
        self, vector: list[float], filters: SearchFilters | None, limit: int
    ) -> list[RetrievedChunk]:
        result = self.client.query_points(
            collection_name=self.collection,
            query=vector,
            query_filter=_to_qdrant_filter(filters),
            limit=limit,
            with_payload=True,
        )
        out = []
        for p in result.points:
            payload = p.payload or {}
            out.append(
                RetrievedChunk(
                    score=p.score,
                    **{k: payload.get(k) for k in RetrievedChunk.model_fields if k != "score"},
                )
            )
        return out


def _to_qdrant_filter(f: SearchFilters | None) -> Filter | None:
    if f is None or f.is_empty():
        return None
    must = []
    if f.tickers:
        must.append(
            FieldCondition(key="ticker", match=MatchAny(any=[t.upper() for t in f.tickers]))
        )
    if f.form_types:
        must.append(FieldCondition(key="form_type", match=MatchAny(any=f.form_types)))
    if f.fiscal_years:
        must.append(FieldCondition(key="fiscal_year", match=MatchAny(any=f.fiscal_years)))
    if f.fiscal_period:
        must.append(FieldCondition(key="fiscal_period", match=MatchValue(value=f.fiscal_period)))
    return Filter(must=must)


@lru_cache
def get_vector_store() -> QdrantVectorStore:
    s = get_settings()
    return QdrantVectorStore(s.qdrant_url, s.qdrant_collection, s.embedding_dim)
