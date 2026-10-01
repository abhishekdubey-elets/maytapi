"""Org knowledge base (RAG): upload -> extract -> chunk -> embed (worker) -> pgvector -> search -> rerank."""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass

from app.core.config import settings
from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.domain.enums import KnowledgeDocumentStatus
from app.infra.embeddings.base import EmbeddingProvider
from app.infra.embeddings.factory import get_embedding_provider
from app.infra.llm.tokens import estimate_tokens
from app.models.agent import KnowledgeChunk, KnowledgeDocument
from app.services.agent.documents import ExtractionError, chunk_text, extract_text

logger = get_logger("agent.knowledge")
_WORD = re.compile(r"[a-z0-9]{3,}")


@dataclass
class SearchHit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    chunk_index: int
    content: str
    similarity: float
    score: float

    def as_dict(self) -> dict:
        return {
            "chunk_id": str(self.chunk_id),
            "document_id": str(self.document_id),
            "document_title": self.document_title,
            "chunk_index": self.chunk_index,
            "content": self.content,
            "similarity": round(self.similarity, 4),
            "score": round(self.score, 4),
        }


class KnowledgeService:
    def __init__(self, uow: UnitOfWork, embedder: EmbeddingProvider | None = None) -> None:
        self.uow = uow
        self.embedder = embedder or get_embedding_provider()

    # ------------------------------------------------------------------ ingestion
    async def create_and_chunk(
        self,
        org_id: uuid.UUID,
        *,
        title: str,
        data: bytes,
        mime_type: str,
        filename: str | None,
        source: str,
        created_by: uuid.UUID | None,
    ) -> KnowledgeDocument:
        """Extract + chunk synchronously (fails fast on bad files); embedding happens in a worker job."""
        doc = KnowledgeDocument(
            organization_id=org_id,
            title=title[:300],
            filename=filename,
            mime_type=mime_type,
            source=source,
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            created_by=created_by,
            status=KnowledgeDocumentStatus.PROCESSING,
        )
        self.uow.knowledge_documents.add(doc)
        await self.uow.flush()
        try:
            chunks = chunk_text(
                extract_text(data, mime_type), size=settings.rag_chunk_size, overlap=settings.rag_chunk_overlap
            )
            if not chunks:
                raise ExtractionError("The document contains no extractable text.")
        except ExtractionError as exc:
            doc.status = KnowledgeDocumentStatus.FAILED
            doc.error = str(exc)
            await self.uow.flush()
            return doc
        for i, content in enumerate(chunks):
            self.uow.knowledge_chunks.add(
                KnowledgeChunk(
                    organization_id=org_id,
                    document_id=doc.id,
                    chunk_index=i,
                    content=content,
                    token_count=estimate_tokens(content),
                )
            )
        doc.chunk_count = len(chunks)
        await self.uow.flush()
        return doc

    async def embed_document(self, doc: KnowledgeDocument) -> KnowledgeDocument:
        """Embed every chunk without a vector, then mark the document READY. Safe to re-run."""
        pending = await self.uow.knowledge_chunks.list_for_document(doc.id, only_unembedded=True)
        try:
            for start in range(0, len(pending), 96):
                batch = pending[start : start + 96]
                vectors = await self.embedder.embed([c.content for c in batch])
                for chunk, vec in zip(batch, vectors, strict=True):
                    chunk.embedding = vec
            doc.status = KnowledgeDocumentStatus.READY
            doc.error = None
        except Exception as exc:
            logger.warning("knowledge_embed_failed", document_id=str(doc.id), error=str(exc)[:300])
            doc.status = KnowledgeDocumentStatus.FAILED
            doc.error = "Embedding failed - retry the upload later."
        await self.uow.flush()
        return doc

    # ------------------------------------------------------------------ search
    async def search(
        self, org_id: uuid.UUID, query: str, *, top_k: int | None = None, min_similarity: float | None = None
    ) -> list[SearchHit]:
        top_k = top_k or settings.rag_top_k
        threshold = settings.rag_min_similarity if min_similarity is None else min_similarity
        vector = await self.embedder.embed_one(query)
        rows = await self.uow.knowledge_chunks.nearest(org_id, vector, limit=top_k * 4)
        hits = [
            SearchHit(
                chunk_id=c.id,
                document_id=d.id,
                document_title=d.title,
                chunk_index=c.chunk_index,
                content=c.content,
                similarity=sim,
                score=sim,
            )
            for c, d, sim in rows
        ]
        return self._rerank(query, hits, top_k=top_k, threshold=threshold)

    @staticmethod
    def _rerank(query: str, hits: list[SearchHit], *, top_k: int, threshold: float) -> list[SearchHit]:
        """0.8 vector + 0.2 lexical overlap, threshold, near-duplicate removal, <=3 chunks per document."""
        q_terms = set(_WORD.findall(query.lower()))
        for h in hits:
            terms = set(_WORD.findall(h.content.lower()))
            lexical = len(q_terms & terms) / len(q_terms) if q_terms else 0.0
            h.score = 0.8 * h.similarity + 0.2 * lexical
        out: list[SearchHit] = []
        seen: set[str] = set()
        per_doc: dict[uuid.UUID, int] = {}
        for h in sorted(hits, key=lambda x: x.score, reverse=True):
            if h.similarity < threshold or h.content[:200] in seen or per_doc.get(h.document_id, 0) >= 3:
                continue
            seen.add(h.content[:200])
            per_doc[h.document_id] = per_doc.get(h.document_id, 0) + 1
            out.append(h)
            if len(out) >= top_k:
                break
        return out
