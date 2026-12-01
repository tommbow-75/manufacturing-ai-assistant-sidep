"""The real embedding model through a real Ollama (marker ollama: skipped unless
OLLAMA_BASE_URL is set). Not verified in the cloud: no model can be downloaded there.

    docker compose --profile rag up -d
    docker compose exec ollama ollama pull granite-embedding:278m
    OLLAMA_BASE_URL=http://127.0.0.1:11434 pytest -m ollama

EMBEDDING_MODEL picks the model (default granite-embedding:278m). The search test uses
Qdrant's in-memory mode, so Qdrant does not need to run.
"""

import math
import os
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from common.config import DEFAULT_EMBEDDING_MODEL
from rag.embedding import OllamaEmbedder
from rag.sop_check import sop_files
from rag.store import SopIndex

pytestmark = pytest.mark.ollama

SOP_DIR = Path(__file__).resolve().parents[2] / "data" / "sop"
MODEL = os.environ.get("EMBEDDING_MODEL", "").strip() or DEFAULT_EMBEDDING_MODEL


@pytest.fixture(scope="module")
def embedder():
    return OllamaEmbedder(os.environ["OLLAMA_BASE_URL"], MODEL)


def test_one_vector_per_text_of_the_model_dimension(embedder):
    vectors = embedder.embed(["鑽針斷了怎麼辦", "冷卻水溫度過高"])
    assert [len(v) for v in vectors] == [embedder.dimension] * 2
    if MODEL == "granite-embedding:278m":
        assert embedder.dimension == 768  # model card (docs/embedding-research.md)


def test_vectors_are_unit_length(embedder):
    [vector] = embedder.embed(["主軸過熱"])
    assert math.sqrt(sum(x * x for x in vector)) == pytest.approx(1.0, abs=1e-3)


def test_a_broken_drill_question_finds_the_drilling_sop(embedder):
    """End-to-end sanity check: a real model, the real SOPs, the right document first.

    Only the document is asserted. Which section ranks where is retrieval quality,
    not correctness: ticket 12 measures it (python -m rag.evaluate, section Hit@k)
    instead of pinning one model's ranking here. First run with granite-embedding:278m
    on the owner's machine: DRL-001 ranked first, but its "異常處理" chunks (Markdown
    tables) were outside the top 3, behind 作業步驟, 名詞定義 and 目的.
    """
    index = SopIndex(QdrantClient(":memory:"), embedder, chunking="heading")
    index.index(sop_files(SOP_DIR))
    hits = index.search("鑽針斷了怎麼辦")
    assert hits[0].doc_id == "DRL-001"


# --- token check (ticket 12) --------------------------------------------------------------


def test_the_model_reports_its_input_limit(embedder):
    limit = embedder.context_length()
    assert limit is not None and limit > 0
    if MODEL == "granite-embedding:278m":
        assert limit == 512  # model card (docs/embedding-research.md)


def test_a_short_text_is_counted_in_tokens_without_truncation(embedder):
    count = embedder.token_count("鑽針斷了怎麼辦")
    assert 1 <= count <= 20  # 7 characters, plus the model's start / end tokens
