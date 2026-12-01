"""The SOP vector index in Qdrant (D23, ADR-009): idempotent indexing and filtered search.

    index = SopIndex(client, embedder, chunking="heading")   # or open_index() from .env
    index.index(paths)      -> IndexReport: added / updated / unchanged / deleted chunks
    index.search(question, top_k=5, process=None, related_failure=None, min_score=None)
                            -> [Hit], best first

One collection per (chunking method, embedding model): "sop__heading__granite-embedding-278m".
Vectors of different models (or sizes) cannot be compared, so they never share a collection,
and ticket 12 can keep several side by side.

Indexing makes the collection mirror the given documents:
- every chunk gets a fixed id, uuid5(chunking/doc_id/seq), and a content hash of what is
  stored (text and metadata);
- same id and same hash: unchanged, not embedded again, not written;
- same id, other hash: updated (embedded again, overwritten); new id: added;
- ids in the collection that no document produces any more (a shorter section list, a
  deleted file): deleted.

Similarity is cosine. Qdrant normalizes the vectors of a Cosine collection when they are
stored, and the score is the dot product of two unit vectors: cos(angle), from -1 (opposite)
through 0 (unrelated) to 1 (same direction). Higher is more similar.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
import warnings
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path

from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from common.config import RagSettings, load_rag_settings
from rag.chunking import CHUNKERS, Chunk, load_sop
from rag.embedding import Embedder, make_embedder
from rag.sop_check import FAILURE_CODES, PROCESSES

DEFAULT_TOP_K = 5  # D33: search_sop returns the best 5 chunks
COLLECTION_PREFIX = "sop"
_ID_NAMESPACE = uuid.UUID("6f1d6f43-5a59-4f0e-9a43-6a1f3f1c0b11")  # fixed: ids must not change
_FILTER_FIELDS = ("doc_id", "process", "related_failures")
_STATUSES = ("added", "updated", "unchanged", "deleted")


class VectorStoreError(RuntimeError):
    """Qdrant is unreachable or the collection does not fit; the message says what to do."""


class IndexNotFoundError(VectorStoreError):
    """The collection for this chunking method and model has not been built yet."""


@dataclass(frozen=True)
class Hit:
    text: str                        # the chunk as embedded: "<文件> > <章節>" line + body
    doc_id: str
    title: str
    section_path: str                # "DRL-001 鑽孔作業與鑽針壽命管理 > 異常處理"
    sections: tuple[str, ...]
    score: float                     # cosine similarity, -1..1
    process: str
    related_failures: tuple[str, ...]
    seq: int
    chunking: str


@dataclass
class IndexReport:
    collection: str
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    deleted: int = 0
    docs: dict[str, dict[str, int]] = field(default_factory=dict)  # doc_id -> the 4 counts

    def _count(self, doc_id: str, status: str) -> None:
        setattr(self, status, getattr(self, status) + 1)
        self.docs.setdefault(doc_id, dict.fromkeys(_STATUSES, 0))[status] += 1


def collection_name(chunking: str, model: str, prefix: str = COLLECTION_PREFIX) -> str:
    """"sop__heading__granite-embedding-278m": Qdrant-safe, readable, one per model."""
    slug = re.sub(r"[^a-z0-9]+", "-", model.lower()).strip("-")
    return f"{prefix}__{chunking}__{slug}"


def point_id(chunking: str, doc_id: str, seq: int) -> str:
    return str(uuid.uuid5(_ID_NAMESPACE, f"{chunking}/{doc_id}/{seq}"))


def _payload(chunk: Chunk) -> dict:
    payload = asdict(chunk)
    payload["sections"] = list(chunk.sections)
    payload["related_failures"] = list(chunk.related_failures)
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    payload["content_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return payload


class SopIndex:
    def __init__(self, client: QdrantClient, embedder: Embedder, *, chunking: str = "heading",
                 prefix: str = COLLECTION_PREFIX):
        if chunking not in CHUNKERS:
            raise ValueError(f"chunking 必須是 {'、'.join(CHUNKERS)} 之一，實際為 {chunking!r}")
        self.client = client
        self.embedder = embedder
        self.chunking = chunking
        self.collection = collection_name(chunking, embedder.name, prefix)
        # shown in error messages: the Qdrant URL, or ":memory:" in the unit tests
        self.location = client.init_options.get("url") or client.init_options.get("location") or "?"

    # --- indexing ---------------------------------------------------------------------

    def index(self, paths: Sequence[str | Path]) -> IndexReport:
        chunks = self._chunks(paths)
        report = IndexReport(self.collection)
        with self._qdrant():
            self._ensure_collection()
            stored = self._stored_hashes()
            todo: list[tuple[str, dict]] = []
            for chunk in chunks:
                pid, payload = point_id(self.chunking, chunk.doc_id, chunk.seq), _payload(chunk)
                old = stored.pop(pid, None)
                if old is not None and old[1] == payload["content_hash"]:
                    report._count(chunk.doc_id, "unchanged")
                    continue
                report._count(chunk.doc_id, "added" if old is None else "updated")
                todo.append((pid, payload))
            if todo:
                vectors = self.embedder.embed([payload["text"] for _, payload in todo])
                self.client.upsert(self.collection, points=[
                    models.PointStruct(id=pid, vector=vector, payload=payload)
                    for (pid, payload), vector in zip(todo, vectors)])
            if stored:  # ids no document produces any more
                self.client.delete(self.collection, points_selector=models.PointIdsList(points=list(stored)))
                for doc_id, _ in stored.values():
                    report._count(doc_id, "deleted")
        return report

    def _chunks(self, paths: Sequence[str | Path]) -> list[Chunk]:
        docs = [load_sop(path) for path in paths]
        clashes = [doc_id for doc_id, n in Counter(d.doc_id for d in docs).items() if n > 1]
        if clashes:
            raise ValueError(f"doc_id {clashes[0]} 出現在 {Counter(d.doc_id for d in docs)[clashes[0]]} 個檔案，"
                             "doc_id 必須唯一（它是索引的鍵）")
        chunker = CHUNKERS[self.chunking]
        return [chunk for doc in docs for chunk in chunker(doc)]

    def _ensure_collection(self) -> None:
        size = self.embedder.dimension
        if self.client.collection_exists(self.collection):
            existing = self.client.get_collection(self.collection).config.params.vectors.size
            if existing != size:
                raise VectorStoreError(
                    f"collection {self.collection} 的向量是 {existing} 維，但 {self.embedder.name} 產生 {size} 維；"
                    "同一個模型名稱換了不同的模型時，請先刪除這個 collection 再重建索引")
            return
        self.client.create_collection(
            self.collection, vectors_config=models.VectorParams(size=size, distance=models.Distance.COSINE))
        with warnings.catch_warnings():
            # Qdrant's in-memory mode (unit tests) ignores payload indexes and warns about it.
            warnings.simplefilter("ignore", UserWarning)
            for name in _FILTER_FIELDS:
                self.client.create_payload_index(self.collection, name, models.PayloadSchemaType.KEYWORD)

    def _stored_hashes(self) -> dict[str, tuple[str, str]]:
        """point id -> (doc_id, content_hash) of everything in the collection."""
        stored: dict[str, tuple[str, str]] = {}
        offset = None
        while True:
            points, offset = self.client.scroll(self.collection, limit=256, offset=offset,
                                                with_payload=["doc_id", "content_hash"], with_vectors=False)
            for point in points:
                stored[str(point.id)] = (point.payload["doc_id"], point.payload["content_hash"])
            if offset is None:
                return stored

    def count(self) -> int:
        with self._qdrant():
            return self.client.count(self.collection).count

    # --- search -----------------------------------------------------------------------

    def search(self, question: str, *, top_k: int = DEFAULT_TOP_K, process: str | None = None,
               related_failure: str | None = None, min_score: float | None = None) -> list[Hit]:
        """The best chunks for a question, best first. Filters are exact matches on the SOP
        metadata; related_failure matches when it is one of the document's codes. min_score
        (cosine) drops weaker hits: the threshold of D33 is calibrated in ticket 12."""
        if top_k < 1:
            raise ValueError(f"top_k 必須至少為 1，實際為 {top_k}")
        if process is not None and process not in PROCESSES:
            raise ValueError(f"process 必須是 {'、'.join(PROCESSES)} 之一，實際為 {process!r}")
        if related_failure is not None and related_failure not in FAILURE_CODES:
            raise ValueError(f"related_failure 必須是 {'、'.join(FAILURE_CODES)} 之一，實際為 {related_failure!r}")
        conditions = [models.FieldCondition(key=key, match=models.MatchValue(value=value))
                      for key, value in (("process", process), ("related_failures", related_failure))
                      if value is not None]
        with self._qdrant():
            if not self.client.collection_exists(self.collection):
                raise IndexNotFoundError(
                    f"尚未建立索引 {self.collection}：請先執行 python -m rag.index --chunking {self.chunking}")
            vector = self.embedder.embed([question])[0]
            points = self.client.query_points(
                self.collection, query=vector, limit=top_k, with_payload=True,
                query_filter=models.Filter(must=conditions) if conditions else None,
            ).points
        # min_score is applied here, not with Qdrant's score_threshold: the in-memory mode
        # drops a score equal to the threshold and the server may keep it; here it is kept.
        return [Hit(
            text=p.payload["text"], doc_id=p.payload["doc_id"], title=p.payload["title"],
            section_path=p.payload["section_path"], sections=tuple(p.payload["sections"]), score=p.score,
            process=p.payload["process"], related_failures=tuple(p.payload["related_failures"]),
            seq=p.payload["seq"], chunking=p.payload["chunking"],
        ) for p in points if min_score is None or p.score >= min_score]

    @contextmanager
    def _qdrant(self) -> Iterator[None]:
        try:
            yield
        except ResponseHandlingException as exc:  # connection refused, timeout, DNS
            raise VectorStoreError(
                f"無法連線到 Qdrant（{self.location}）：{exc}。請先啟動："
                "docker compose --profile rag up -d（或設定 QDRANT_URL）") from exc
        except UnexpectedResponse as exc:
            raise VectorStoreError(f"Qdrant 回應錯誤（{self.location}）：HTTP {exc.status_code} {exc.content!r}") from exc


def open_index(settings: RagSettings | None = None, *, chunking: str = "heading") -> SopIndex:
    """The index the settings point at (QDRANT_URL, EMBEDDING_PROVIDER, EMBEDDING_MODEL)."""
    settings = settings or load_rag_settings()
    client = QdrantClient(url=settings.qdrant_url, timeout=30, check_compatibility=False)
    return SopIndex(client, make_embedder(settings), chunking=chunking)
