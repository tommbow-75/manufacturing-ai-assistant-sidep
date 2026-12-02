"""Spec for the SOP index (D23, D25, D33): Qdrant in memory + the deterministic fake
embedding, so no container and no model are needed.

    index = SopIndex(QdrantClient(":memory:"), FakeEmbedder(), chunking="heading")
    index.index(paths) -> IndexReport(added, updated, unchanged, deleted, ...)
    index.search(question, top_k=5, process=None, related_failure=None, min_score=None) -> [Hit]

The fake embedding scores by shared characters, so the questions below share words with the
section they should find. The same tests against the Qdrant server are in
tests/integration/test_qdrant_server.py (marker qdrant).
"""

import socket
from pathlib import Path

import pytest
from qdrant_client import QdrantClient, models

from rag.chunking import load_sop
from rag.embedding import FakeEmbedder
from rag.store import IndexNotFoundError, SopIndex, VectorStoreError, collection_name

DOCS = {
    "DRL-901": """---
doc_id: DRL-901
title: 鑽孔測試
process: drilling
related_failures: [TWF, OSF]
version: "1.0"
---

## 目的

預防鑽針斷針。

## 異常處理

| 現象 | 可能原因 | 處置方式 |
|---|---|---|
| 鑽針斷針 | 鑽針超過壽命 | 停機換針 |
""",
    "EQP-901": """---
doc_id: EQP-901
title: 冷卻測試
process: equipment
related_failures: [HDF]
version: "1.0"
---

## 目的

預防主軸過熱。

## 異常處理

| 現象 | 可能原因 | 處置方式 |
|---|---|---|
| 冷卻水溫度過高 | 冷卻水不足 | 補充冷卻水 |
""",
    "QA-901": """---
doc_id: QA-901
title: 管制圖測試
process: quality
related_failures: [PWF, GENERAL]
version: "1.0"
---

## 目的

判讀功率管制圖。
""",
}


class CountingEmbedder(FakeEmbedder):
    """The fake embedder, also recording every text it was asked to embed."""

    def __init__(self):
        super().__init__()
        self.texts: list[str] = []

    def embed(self, texts):
        self.texts += list(texts)
        return super().embed(texts)


@pytest.fixture
def sop_dir(tmp_path) -> Path:
    for doc_id, text in DOCS.items():
        (tmp_path / f"{doc_id}.md").write_text(text, encoding="utf-8")
    return tmp_path


def paths(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.md"))


@pytest.fixture
def embedder():
    return CountingEmbedder()


@pytest.fixture
def index(embedder):
    return SopIndex(QdrantClient(":memory:"), embedder, chunking="heading")


def counts(report):
    return (report.added, report.updated, report.unchanged, report.deleted)


# --- collection names --------------------------------------------------------------------


def test_collection_name_holds_the_chunking_method_and_the_model():
    assert collection_name("heading", "granite-embedding:278m") == "sop__heading__granite-embedding-278m"
    assert collection_name("fixed", "fake-ngram-512") == "sop__fixed__fake-ngram-512"


def test_index_uses_the_collection_of_its_chunking_and_model(index):
    assert index.collection == "sop__heading__fake-ngram-512"


# --- indexing is idempotent ----------------------------------------------------------------


def test_first_run_adds_one_point_per_chunk(index, sop_dir):
    report = index.index(paths(sop_dir))
    assert counts(report) == (5, 0, 0, 0)  # DRL-901: 2 sections, EQP-901: 2, QA-901: 1
    assert index.count() == 5
    assert report.docs == {"DRL-901": {"added": 2, "updated": 0, "unchanged": 0, "deleted": 0},
                           "EQP-901": {"added": 2, "updated": 0, "unchanged": 0, "deleted": 0},
                           "QA-901": {"added": 1, "updated": 0, "unchanged": 0, "deleted": 0}}


def test_second_run_writes_and_embeds_nothing(index, embedder, sop_dir):
    index.index(paths(sop_dir))
    embedder.texts.clear()
    report = index.index(paths(sop_dir))
    assert counts(report) == (0, 0, 5, 0)
    assert embedder.texts == []
    assert index.count() == 5


def test_an_edited_section_is_the_only_chunk_embedded_again(index, embedder, sop_dir):
    index.index(paths(sop_dir))
    embedder.texts.clear()
    drl = sop_dir / "DRL-901.md"
    drl.write_text(drl.read_text(encoding="utf-8").replace("預防鑽針斷針。", "預防鑽針斷針與過負荷。"), encoding="utf-8")
    report = index.index(paths(sop_dir))
    assert counts(report) == (0, 1, 4, 0)
    assert embedder.texts == ["DRL-901 鑽孔測試 > 目的\n預防鑽針斷針與過負荷。"]
    assert index.count() == 5
    [hit] = index.search("預防鑽針斷針與過負荷", top_k=1)
    assert hit.text == "DRL-901 鑽孔測試 > 目的\n預防鑽針斷針與過負荷。"


def test_a_removed_section_leaves_no_old_chunk_behind(index, sop_dir):
    index.index(paths(sop_dir))
    eqp = sop_dir / "EQP-901.md"
    eqp.write_text(eqp.read_text(encoding="utf-8").split("## 異常處理")[0], encoding="utf-8")
    report = index.index(paths(sop_dir))
    assert counts(report) == (0, 0, 4, 1)
    assert report.docs["EQP-901"] == {"added": 0, "updated": 0, "unchanged": 1, "deleted": 1}
    assert index.count() == 4
    assert all("冷卻水溫度過高" not in hit.text for hit in index.search("冷卻水溫度過高", top_k=10))


def test_a_deleted_document_leaves_no_old_chunk_behind(index, sop_dir):
    index.index(paths(sop_dir))
    (sop_dir / "QA-901.md").unlink()
    report = index.index(paths(sop_dir))
    assert counts(report) == (0, 0, 4, 1)
    assert report.docs["QA-901"] == {"added": 0, "updated": 0, "unchanged": 0, "deleted": 1}
    assert {hit.doc_id for hit in index.search("判讀功率管制圖", top_k=10)} == {"DRL-901", "EQP-901"}


def test_a_metadata_change_updates_the_chunks_and_the_filters(index, sop_dir):
    index.index(paths(sop_dir))
    qa = sop_dir / "QA-901.md"
    qa.write_text(qa.read_text(encoding="utf-8").replace("process: quality", "process: inspection"), encoding="utf-8")
    report = index.index(paths(sop_dir))
    assert counts(report) == (0, 1, 4, 0)
    assert [hit.doc_id for hit in index.search("管制圖", process="inspection")] == ["QA-901"]
    assert index.search("管制圖", process="quality") == []


def test_heading_and_fixed_chunks_live_in_separate_collections(embedder, sop_dir):
    client = QdrantClient(":memory:")
    heading = SopIndex(client, embedder, chunking="heading")
    fixed = SopIndex(client, embedder, chunking="fixed")
    heading.index(paths(sop_dir))
    fixed.index(paths(sop_dir))
    assert (heading.count(), fixed.count()) == (5, 3)  # fixed: each short document is one window
    assert sorted(c.name for c in client.get_collections().collections) == [
        "sop__fixed__fake-ngram-512", "sop__heading__fake-ngram-512"]


def test_two_files_with_the_same_doc_id_are_refused(index, sop_dir, tmp_path):
    # Inside one folder the file name already fixes the doc_id (rag.sop_check); two folders can clash.
    other = tmp_path / "copy"
    other.mkdir()
    (other / "QA-901.md").write_text(DOCS["QA-901"], encoding="utf-8")
    with pytest.raises(ValueError, match="doc_id QA-901 出現在 2 個檔案"):
        index.index([*paths(sop_dir), other / "QA-901.md"])


def test_a_collection_with_another_vector_size_is_refused(embedder, sop_dir):
    client = QdrantClient(":memory:")
    client.create_collection("sop__heading__fake-ngram-512",
                             vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE))
    with pytest.raises(VectorStoreError, match="3 維.*512 維"):
        SopIndex(client, embedder).index(paths(sop_dir))


# --- search -----------------------------------------------------------------------------


@pytest.fixture
def indexed(index, sop_dir):
    index.index(paths(sop_dir))
    return index


def test_search_returns_the_best_section_first_with_its_citation(indexed):
    hits = indexed.search("鑽針斷針怎麼處置")
    top = hits[0]
    assert (top.doc_id, top.section_path, top.sections) == ("DRL-901", "DRL-901 鑽孔測試 > 異常處理", ("異常處理",))
    assert top.text == ("DRL-901 鑽孔測試 > 異常處理\n| 現象 | 可能原因 | 處置方式 |\n|---|---|---|\n"
                        "| 鑽針斷針 | 鑽針超過壽命 | 停機換針 |")
    assert (top.process, top.related_failures, top.seq, top.chunking) == ("drilling", ("TWF", "OSF"), 1, "heading")


def test_search_returns_at_most_top_k_hits_sorted_by_score(indexed):
    hits = indexed.search("鑽針斷針怎麼處置")
    assert len(hits) == 5  # default top_k = 5, and there are exactly 5 chunks
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    assert len(indexed.search("鑽針斷針怎麼處置", top_k=2)) == 2


def test_score_is_the_cosine_similarity_so_the_same_text_scores_1(indexed):
    [hit] = indexed.search("QA-901 管制圖測試 > 目的\n判讀功率管制圖。", top_k=1)
    assert hit.score == pytest.approx(1.0, abs=1e-6)


def test_process_filter_keeps_only_that_process(indexed):
    hits = indexed.search("鑽針斷針怎麼處置", process="equipment")
    assert [h.doc_id for h in hits] == ["EQP-901", "EQP-901"]


def test_related_failure_filter_matches_any_code_in_the_list(indexed):
    assert {h.doc_id for h in indexed.search("預防", related_failure="OSF")} == {"DRL-901"}
    assert {h.doc_id for h in indexed.search("預防", related_failure="GENERAL")} == {"QA-901"}


def test_both_filters_together_must_both_match(indexed):
    assert indexed.search("預防", process="drilling", related_failure="HDF") == []


def test_min_score_drops_hits_below_it(indexed):
    question = "鑽針斷針怎麼處置"
    everything = indexed.search(question)
    threshold = everything[1].score
    kept = indexed.search(question, min_score=threshold)
    assert [(h.doc_id, h.seq) for h in kept] == [(h.doc_id, h.seq) for h in everything if h.score >= threshold]
    assert indexed.search(question, min_score=1.01) == []  # cosine never exceeds 1


@pytest.mark.parametrize("kwargs, message", [
    ({"process": "drill"}, "process 必須是 drilling、equipment、quality、routing、plating、inspection 之一，實際為 'drill'"),
    ({"related_failure": "twf"}, "related_failure 必須是 TWF、HDF、PWF、OSF、RNF、GENERAL 之一，實際為 'twf'"),
    ({"top_k": 0}, "top_k 必須至少為 1，實際為 0"),
])
def test_bad_filters_are_refused_with_the_allowed_values(indexed, kwargs, message):
    with pytest.raises(ValueError, match=message):
        indexed.search("斷針", **kwargs)


def test_search_before_indexing_says_to_build_the_index(index):
    with pytest.raises(IndexNotFoundError, match="尚未建立索引 sop__heading__fake-ngram-512.*python -m rag.index"):
        index.search("斷針")


def test_qdrant_not_running_is_a_readable_error_naming_the_url(embedder, sop_dir):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    index = SopIndex(QdrantClient(url=f"http://127.0.0.1:{port}", timeout=2, check_compatibility=False), embedder)
    with pytest.raises(VectorStoreError, match=f"無法連線到 Qdrant（http://127.0.0.1:{port}）"):
        index.search("斷針")
    with pytest.raises(VectorStoreError, match=f"無法連線到 Qdrant（http://127.0.0.1:{port}）"):
        index.index(paths(sop_dir))
