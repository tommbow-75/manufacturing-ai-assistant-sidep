"""The SOP index against a real Qdrant server (marker qdrant: skipped unless QDRANT_URL is
set). The unit tests use Qdrant's in-memory mode, which is a separate Python implementation
that ignores payload indexes; this checks the server: the indexes exist, the filters work,
and re-indexing is idempotent. Uses the fake embedding (no model needed) and a collection
prefix of its own, removed afterwards, so the real index is never touched.

    docker compose --profile rag up -d qdrant
    QDRANT_URL=http://127.0.0.1:6333 pytest -m qdrant
"""

import os
import uuid
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from rag.embedding import FakeEmbedder
from rag.sop_check import sop_files
from rag.store import SopIndex

pytestmark = pytest.mark.qdrant

SOP_DIR = Path(__file__).resolve().parents[2] / "data" / "sop"


@pytest.fixture
def server_index():
    client = QdrantClient(url=os.environ["QDRANT_URL"], timeout=10, check_compatibility=False)
    index = SopIndex(client, FakeEmbedder(), chunking="heading", prefix=f"pytest{uuid.uuid4().hex[:8]}")
    yield index
    client.delete_collection(index.collection)


def test_the_server_index_is_idempotent_and_has_the_filter_indexes(server_index):
    first = server_index.index(sop_files(SOP_DIR))
    again = server_index.index(sop_files(SOP_DIR))
    assert first.added == server_index.count() > 0
    assert (again.added, again.updated, again.unchanged, again.deleted) == (0, 0, first.added, 0)
    schema = server_index.client.get_collection(server_index.collection).payload_schema
    assert sorted(schema) == ["doc_id", "process", "related_failures"]


def test_the_server_applies_both_filters(server_index):
    server_index.index(sop_files(SOP_DIR))
    hits = server_index.search("鑽針斷針怎麼辦", process="equipment", related_failure="HDF")
    assert hits and {h.doc_id for h in hits} == {"EQP-001"}
    assert {h.doc_id for h in server_index.search("管制圖", related_failure="GENERAL", top_k=20)} == {"EQP-003", "QA-001"}
