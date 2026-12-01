"""Embedding providers behind one thin interface (D24, D40, ADR-010).

    embedder = make_embedder(load_rag_settings())   # EMBEDDING_PROVIDER, EMBEDDING_MODEL
    embedder.embed(["文字一", "文字二"]) -> [[...], [...]]
    embedder.dimension, embedder.name

Changing the model at the D24/D40 checkpoint is a .env change: EMBEDDING_MODEL=<other>.
The index keeps one Qdrant collection per model (rag.store), so models never mix.

- OllamaEmbedder: POST {base_url}/api/embed {"model", "input": [...]} -> {"embeddings":
  [[...], ...]} (docs/embedding-research.md section 4).
- FakeEmbedder: a deterministic hash of character 1- and 2-grams. Texts that share
  characters score higher, which is enough to test indexing and search without a model;
  the scores mean nothing semantically. Used by the unit tests and the cloud demos.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from typing import Protocol

import httpx

from common.config import RagSettings

Vector = list[float]

DEFAULT_FAKE_DIMENSION = 512
DEFAULT_BATCH_SIZE = 32
DEFAULT_OLLAMA_TIMEOUT_S = 120.0  # the first call loads the model into memory


class Embedder(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def dimension(self) -> int: ...

    def embed(self, texts: Sequence[str]) -> list[Vector]: ...


class EmbeddingError(RuntimeError):
    """The embedding provider could not turn the texts into vectors; the message says why."""


class FakeEmbedder:
    """Character 1- and 2-gram counts hashed into `dimension` buckets, L2-normalized."""

    _IGNORED = re.compile(r"[\s|#*>\-:]+")  # whitespace and Markdown markup carry no content

    def __init__(self, dimension: int = DEFAULT_FAKE_DIMENSION):
        self._dimension = dimension

    @property
    def name(self) -> str:
        return f"fake-ngram-{self._dimension}"

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> Vector:
        chars = self._IGNORED.sub("", text.lower())
        grams = list(chars) + [chars[i:i + 2] for i in range(len(chars) - 1)]
        vector = [0.0] * self._dimension
        for gram in grams:
            # blake2b, not hash(): Python randomizes str hashes per process
            digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
            vector[int.from_bytes(digest, "big") % self._dimension] += 1.0
        norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        return [x / norm for x in vector]


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str, *, timeout_s: float = DEFAULT_OLLAMA_TIMEOUT_S,
                 batch_size: int = DEFAULT_BATCH_SIZE, client: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.batch_size = batch_size
        self._client = client or httpx.Client(base_url=self.base_url, timeout=timeout_s)
        self._dimension: int | None = None

    @property
    def name(self) -> str:
        return self.model

    @property
    def dimension(self) -> int:
        """Asked from the model itself (one short call), so no table of models is needed."""
        if self._dimension is None:
            self._dimension = len(self.embed(["dimension"])[0])
        return self._dimension

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        vectors: list[Vector] = []
        for start in range(0, len(texts), self.batch_size):
            vectors += self._embed_batch(list(texts[start:start + self.batch_size]))
        return vectors

    def _embed_batch(self, texts: list[str]) -> list[Vector]:
        try:
            response = self._client.post("/api/embed", json={"model": self.model, "input": texts})
        except httpx.TransportError as exc:
            raise EmbeddingError(
                f"無法連線到 Ollama（{self.base_url}）：{exc}。請先啟動："
                "docker compose --profile rag up -d（或設定 OLLAMA_BASE_URL）") from exc
        if response.status_code == 404:
            raise EmbeddingError(
                f"Ollama 沒有模型 {self.model}（{_error_text(response)}）。請先下載："
                f"docker compose exec ollama ollama pull {self.model}")
        if response.status_code != 200:
            raise EmbeddingError(f"Ollama 回應 HTTP {response.status_code}：{_error_text(response)}")
        embeddings = response.json().get("embeddings") or []
        if len(embeddings) != len(texts):
            raise EmbeddingError(f"Ollama 收到 {len(texts)} 段文字，卻回傳了 {len(embeddings)} 個向量")
        return [[float(x) for x in vector] for vector in embeddings]


def _error_text(response: httpx.Response) -> str:
    try:
        return str(response.json().get("error", response.text))
    except ValueError:
        return response.text


def make_embedder(settings: RagSettings) -> Embedder:
    if settings.embedding_provider == "fake":
        return FakeEmbedder()
    return OllamaEmbedder(settings.ollama_base_url, settings.embedding_model)
