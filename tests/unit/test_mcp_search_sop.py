"""Spec for the search_sop MCP tool (ticket 15, D33), seen from an MCP client.

    search_sop(question, process=None, related_failure=None)
        -> structured: found, results[rank, doc_id, title, section_path, cite_as, score, text], ...

Qdrant runs in memory with the deterministic fake embedding (scores by shared characters),
so no container and no model are needed. The threshold is SOP_MIN_SCORE
(settings.rag.sop_min_score); the tests pick thresholds from the scores the index returns.
"""

import json
import socket
from pathlib import Path

import anyio
import pytest
from mcp import Client
from qdrant_client import QdrantClient, models

from common.config import McpSettings, RagSettings
from mcp_server.server import create_server
from rag.embedding import FakeEmbedder, OllamaEmbedder
from rag.store import SopIndex, collection_name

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
QUESTION = "鑽針斷針怎麼處置"


@pytest.fixture(scope="module")
def index(tmp_path_factory) -> SopIndex:
    folder = tmp_path_factory.mktemp("sop")
    for doc_id, text in DOCS.items():
        (folder / f"{doc_id}.md").write_text(text, encoding="utf-8")
    index = SopIndex(QdrantClient(":memory:"), FakeEmbedder(), chunking="heading")
    index.index(sorted(folder.glob("*.md")))
    return index


def settings_with(tmp_path: Path, min_score: float | None) -> McpSettings:
    rag = RagSettings(qdrant_url="http://qdrant.test", embedding_provider="fake", embedding_model="unused",
                      ollama_base_url="http://ollama.test", sop_min_score=min_score)
    return McpSettings(readonly_db=None, unavailable_reason="not needed", log_dir=tmp_path / "logs", rag=rag)


def search(settings, args, index=None, factory=None):
    factory = factory or (lambda: index)

    async def main():
        async with Client(create_server(settings, sop_index_factory=factory)) as client:
            return await client.call_tool("search_sop", args)
    return anyio.run(main)


def text_of(result) -> str:
    return "".join(block.text for block in result.content)


def log_records(settings) -> list[dict]:
    path = settings.log_dir / "search_sop.log"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# --- the tool listing -------------------------------------------------------------------


def test_the_tool_offers_the_filters_and_asks_for_citations(tmp_path, index):
    async def main():
        async with Client(create_server(settings_with(tmp_path, 0.5), sop_index_factory=lambda: index)) as client:
            return {t.name: t for t in (await client.list_tools()).tools}
    tool = anyio.run(main)["search_sop"]

    props = tool.input_schema["properties"]
    assert tool.input_schema["required"] == ["question"]
    assert props["process"]["anyOf"][0]["enum"] == ["drilling", "equipment", "quality", "routing", "plating",
                                                    "inspection"]
    assert props["related_failure"]["anyOf"][0]["enum"] == ["TWF", "HDF", "PWF", "OSF", "RNF", "GENERAL"]
    assert "cite every point with its doc_id and" in tool.description
    assert "If `found` is 0" in tool.description


# --- results ----------------------------------------------------------------------------


def test_returns_at_most_five_passages_with_their_source_best_first(tmp_path, index):
    result = search(settings_with(tmp_path, -1.0), {"question": QUESTION}, index)

    assert not result.is_error, text_of(result)
    data = result.structured_content
    assert data["found"] == 5 == len(data["results"])  # 5 chunks in the index, all above -1
    top = data["results"][0]
    assert (top["rank"], top["doc_id"], top["title"]) == (1, "DRL-901", "鑽孔測試")
    assert top["section_path"] == "DRL-901 鑽孔測試 > 異常處理"
    assert top["cite_as"] == "DRL-901〈異常處理〉"
    assert top["text"].startswith("| 現象 |")  # the body, without the path line
    scores = [r["score"] for r in data["results"]]
    assert scores == sorted(scores, reverse=True)
    assert "cite" in data["instruction"]


def test_passages_below_the_threshold_are_left_out(tmp_path, index):
    scores = [hit.score for hit in index.search(QUESTION)]
    threshold = scores[1]  # keeps the two best (a tie would keep more, which this data does not have)

    data = search(settings_with(tmp_path, threshold), {"question": QUESTION}, index).structured_content

    assert data["min_score"] == threshold
    assert data["found"] == 2
    assert all(r["score"] >= round(threshold, 4) for r in data["results"])


def test_an_unrelated_question_gets_an_explicit_empty_answer_not_an_error(tmp_path, index):
    question = "今天員工餐廳的午餐菜單是什麼"
    best = index.search(question)[0].score
    settings = settings_with(tmp_path, best + 0.01)  # just above the best passage

    result = search(settings, {"question": question}, index)

    assert not result.is_error
    data = result.structured_content
    assert data["found"] == 0 and data["results"] == []
    assert "找不到足夠相關的段落" in data["message"]
    assert "instead of answering from general knowledge" in data["message"]
    assert log_records(settings)[-1]["found"] == 0


def test_the_process_filter_keeps_only_that_process(tmp_path, index):
    data = search(settings_with(tmp_path, -1.0), {"question": QUESTION, "process": "equipment"},
                  index).structured_content
    assert {r["doc_id"] for r in data["results"]} == {"EQP-901"}
    assert data["filters"] == {"process": "equipment", "related_failure": None}


def test_the_related_failure_filter_matches_any_listed_failure_mode(tmp_path, index):
    data = search(settings_with(tmp_path, -1.0), {"question": "預防", "related_failure": "GENERAL"},
                  index).structured_content
    assert {r["doc_id"] for r in data["results"]} == {"QA-901"}


def test_an_empty_result_under_filters_suggests_searching_without_them(tmp_path, index):
    data = search(settings_with(tmp_path, -1.0),
                  {"question": "預防", "process": "drilling", "related_failure": "HDF"}, index).structured_content
    assert data["found"] == 0 and "without them" in data["message"]


@pytest.mark.parametrize("args, field", [
    ({"question": QUESTION, "process": "drill"}, "process"),
    ({"question": QUESTION, "related_failure": "twf"}, "related_failure"),
    ({"question": ""}, "question"),
    ({}, "question"),
])
def test_bad_arguments_are_refused_naming_the_field(tmp_path, index, args, field):
    result = search(settings_with(tmp_path, -1.0), args, index)
    assert result.is_error and field in text_of(result)


def test_without_a_threshold_it_warns_that_everything_is_returned(tmp_path, index):
    data = search(settings_with(tmp_path, None), {"question": "今天午餐吃什麼"}, index).structured_content
    assert data["found"] == 5 and data["min_score"] is None
    assert any("SOP_MIN_SCORE is empty" in w for w in data["warnings"])
    assert any("fake test embedding" in w for w in data["warnings"])


def test_every_call_is_logged_with_its_hits(tmp_path, index):
    settings = settings_with(tmp_path, -1.0)
    search(settings, {"question": QUESTION, "process": "drilling"}, index)

    record = log_records(settings)[-1]
    assert (record["tool"], record["status"], record["question"], record["process"]) == \
        ("search_sop", "ok", QUESTION, "drilling")
    assert record["min_score"] == -1.0 and record["found"] == 2
    assert record["hits"][0]["doc_id"] == "DRL-901"


# --- services that are down -------------------------------------------------------------


def closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_qdrant_not_running_is_a_readable_error(tmp_path):
    port = closed_port()
    down = SopIndex(QdrantClient(url=f"http://127.0.0.1:{port}", timeout=2, check_compatibility=False),
                    FakeEmbedder())
    settings = settings_with(tmp_path, 0.5)

    result = search(settings, {"question": QUESTION}, down)

    assert result.is_error
    assert f"無法連線到 Qdrant（http://127.0.0.1:{port}）" in text_of(result)
    assert "docker compose --profile rag up -d" in text_of(result)
    assert log_records(settings)[-1]["status"] == "error"


def test_ollama_not_running_is_a_readable_error(tmp_path):
    port = closed_port()
    embedder = OllamaEmbedder(f"http://127.0.0.1:{port}", "granite-embedding:278m", timeout_s=2)
    client = QdrantClient(":memory:")
    client.create_collection(collection_name("heading", embedder.name),
                             vectors_config=models.VectorParams(size=4, distance=models.Distance.COSINE))
    index = SopIndex(client, embedder, chunking="heading")

    result = search(settings_with(tmp_path, 0.5), {"question": QUESTION}, index)

    assert result.is_error and f"無法連線到 Ollama（http://127.0.0.1:{port}）" in text_of(result)


def test_an_index_that_was_never_built_says_how_to_build_it(tmp_path):
    empty = SopIndex(QdrantClient(":memory:"), FakeEmbedder(), chunking="heading")
    result = search(settings_with(tmp_path, 0.5), {"question": QUESTION}, empty)
    assert result.is_error and "python -m rag.index" in text_of(result)


def test_an_index_that_cannot_be_opened_is_retried_on_the_next_call(tmp_path, index):
    attempts = []

    def factory():
        attempts.append(1)
        if len(attempts) == 1:
            raise ValueError("bad QDRANT_URL")
        return index

    async def main():
        async with Client(create_server(settings_with(tmp_path, -1.0), sop_index_factory=factory)) as client:
            return [await client.call_tool("search_sop", {"question": QUESTION}) for _ in range(3)]
    first, second, third = anyio.run(main)

    assert first.is_error and "bad QDRANT_URL" in text_of(first)
    assert not second.is_error and not third.is_error
    assert len(attempts) == 2  # opened once it worked, then reused


def test_invalid_rag_settings_are_reported_by_the_tool(tmp_path):
    settings = McpSettings(readonly_db=None, unavailable_reason="x", log_dir=tmp_path / "logs", rag=None,
                           rag_unavailable_reason="SOP_MIN_SCORE must be a number between -1 and 1")
    result = search(settings, {"question": QUESTION}, factory=lambda: pytest.fail("must not open the index"))
    assert result.is_error and "SOP_MIN_SCORE must be a number" in text_of(result)


def test_without_a_factory_it_opens_the_index_of_sop_chunking(tmp_path, monkeypatch, index):
    # ticket 16: SOP_CHUNKING picks the collection (fixed won the evaluation of ticket 12)
    opened = []

    def fake_open_index(rag, *, chunking):
        opened.append((rag.qdrant_url, chunking))
        return index

    monkeypatch.setattr("mcp_server.search_sop.open_index", fake_open_index)
    rag = RagSettings(qdrant_url="http://qdrant.test", embedding_provider="fake", embedding_model="unused",
                      ollama_base_url="http://ollama.test", sop_min_score=-1.0, sop_chunking="fixed")
    settings = McpSettings(readonly_db=None, unavailable_reason="x", log_dir=tmp_path / "logs", rag=rag)

    async def main():
        async with Client(create_server(settings)) as client:
            return await client.call_tool("search_sop", {"question": QUESTION})
    result = anyio.run(main)

    assert opened == [("http://qdrant.test", "fixed")]
    assert result.structured_content["index"] == index.collection
    assert log_records(settings)[-1]["index"] == index.collection
