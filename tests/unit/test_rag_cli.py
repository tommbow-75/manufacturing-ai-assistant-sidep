"""Spec for the two commands (ticket 11):

    python -m rag.index [--chunking heading|fixed] [--dry-run] [SOP_DIR]
    python -m rag.search "問題" [--process ...] [--failure ...] [--top-k 5] [--min-score ...]

main() takes the index factory as a parameter: here it returns an index on Qdrant's
in-memory mode with the fake embedding, shared by both commands within one test.
Without --chunking both commands use SOP_CHUNKING (ticket 16); the tests below set it to
heading, so their expected output does not depend on the owner's .env.
"""

import pytest
from qdrant_client import QdrantClient

from rag import index as index_cli
from rag import search as search_cli
from rag.embedding import FakeEmbedder
from rag.store import SopIndex

DRL = """---
doc_id: DRL-901
title: 鑽孔測試
process: drilling
related_failures: [TWF, OSF]
version: "1.0"
---

## 目的

預防鑽針斷針。

## 適用範圍

鑽孔機。

## 權責

操作員換針。

## 名詞定義

TWF：刀具磨耗故障。

## 作業步驟

1. 達到換針時間就換針。

## 異常處理

| 現象 | 可能原因 | 處置方式 |
|---|---|---|
| 鑽針斷針 | 鑽針超過壽命 | 停機換針 |

## 紀錄與參考文件

- 換針紀錄表。
"""


@pytest.fixture(autouse=True)
def heading_by_default(monkeypatch):
    monkeypatch.setenv("SOP_CHUNKING", "heading")


@pytest.fixture
def sop_dir(tmp_path):
    folder = tmp_path / "sop"
    folder.mkdir()
    (folder / "DRL-901.md").write_text(DRL, encoding="utf-8")
    (folder / "EQP-901.md").write_text(
        DRL.replace("DRL-901", "EQP-901").replace("鑽孔測試", "冷卻測試").replace("process: drilling", "process: equipment")
           .replace("[TWF, OSF]", "[HDF]").replace("鑽針斷針 | 鑽針超過壽命 | 停機換針", "冷卻水溫度過高 | 冷卻水不足 | 補充冷卻水"),
        encoding="utf-8")
    return folder


@pytest.fixture
def factory():
    client = QdrantClient(":memory:")
    return lambda chunking="heading": SopIndex(client, FakeEmbedder(), chunking=chunking)


def run_index(capsys, factory, *args):
    code = index_cli.main([*args], index_factory=factory)
    return code, capsys.readouterr().out


def test_index_reports_every_document_and_the_totals(capsys, factory, sop_dir):
    code, out = run_index(capsys, factory, str(sop_dir))
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == f"SOP 索引：{sop_dir}（2 份）→ collection sop__heading__fake-ngram-512"
    assert "假 embedding" in lines[2]
    assert lines[3:] == [
        "  DRL-901  新增 7  更新 0  未變動 0  刪除 0",
        "  EQP-901  新增 7  更新 0  未變動 0  刪除 0",
        "結果：新增 14、更新 0、未變動 0、刪除 0（collection 共 14 段）",
    ]


def test_index_twice_reports_everything_unchanged(capsys, factory, sop_dir):
    run_index(capsys, factory, str(sop_dir))
    code, out = run_index(capsys, factory, str(sop_dir))
    assert code == 0
    assert out.splitlines()[-1] == "結果：新增 0、更新 0、未變動 14、刪除 0（collection 共 14 段）"


def test_index_of_a_removed_document_reports_its_deleted_chunks(capsys, factory, sop_dir):
    run_index(capsys, factory, str(sop_dir))
    (sop_dir / "EQP-901.md").unlink()
    code, out = run_index(capsys, factory, str(sop_dir))
    assert out.splitlines()[3:] == [
        "  DRL-901  新增 0  更新 0  未變動 7  刪除 0",
        "  EQP-901  新增 0  更新 0  未變動 0  刪除 7",
        "結果：新增 0、更新 0、未變動 7、刪除 7（collection 共 7 段）",
    ]


def test_fixed_chunking_goes_to_its_own_collection(capsys, factory, sop_dir):
    code, out = run_index(capsys, factory, "--chunking", "fixed", str(sop_dir))
    assert out.splitlines()[0] == f"SOP 索引：{sop_dir}（2 份）→ collection sop__fixed__fake-ngram-512"
    assert out.splitlines()[-1] == "結果：新增 2、更新 0、未變動 0、刪除 0（collection 共 2 段）"


def test_dry_run_only_chunks_and_prints_counts_and_lengths(capsys, sop_dir):
    def no_index(chunking="heading"):
        raise AssertionError("--dry-run must not open the index")

    code, out = run_index(capsys, no_index, "--dry-run", str(sop_dir))
    assert code == 0
    assert out.splitlines()[-1].startswith("合計 14 段：最短 ")


def test_a_document_failing_the_format_check_is_not_indexed(capsys, factory, sop_dir):
    (sop_dir / "EQP-901.md").write_text(DRL.replace("## 權責", "## 責任").replace("DRL-901", "EQP-901"), encoding="utf-8")
    code, out = run_index(capsys, factory, str(sop_dir))
    assert code == 1
    assert "EQP-901.md: 章節「責任」: 未定義的章節（其他內容請放進既有章節的 ### 小節）" in out
    assert out.splitlines()[-1] == "未建立索引：請先修正格式（python -m rag.sop_check）"


def test_search_prints_rank_score_citation_and_text(capsys, factory, sop_dir):
    run_index(capsys, factory, str(sop_dir))
    code = search_cli.main(["鑽針斷針怎麼處置", "--top-k", "2"], index_factory=factory)
    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert lines[0] == "問題：鑽針斷針怎麼處置（前 2 段）"
    assert "假 embedding" in lines[1]
    assert lines[2].startswith("1. 分數 0.")
    assert lines[2].endswith("  DRL-901 鑽孔測試 > 異常處理  [DRL-901 第 6 段]")
    assert lines[3] == "   | 現象 | 可能原因 | 處置方式 | |---|---|---| | 鑽針斷針 | 鑽針超過壽命 | 停機換針 |"
    assert lines[4].startswith("2. 分數 0.")


def test_search_filters_are_shown_and_applied(capsys, factory, sop_dir):
    run_index(capsys, factory, str(sop_dir))
    search_cli.main(["鑽針斷針怎麼處置", "--process", "equipment", "--failure", "HDF"], index_factory=factory)
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "問題：鑽針斷針怎麼處置（過濾：process=equipment、related_failure=HDF；前 5 段）"
    ranked = [line for line in lines if line[:1].isdigit()]
    assert ranked and all("EQP-901" in line for line in ranked)


def test_search_with_nothing_left_says_so(capsys, factory, sop_dir):
    run_index(capsys, factory, str(sop_dir))
    code = search_cli.main(["斷針", "--process", "quality"], index_factory=factory)
    assert code == 0
    assert capsys.readouterr().out.splitlines()[-1] == "找不到符合條件的段落"


def test_search_errors_are_one_readable_line_and_exit_code_2(capsys, factory):
    code = search_cli.main(["斷針"], index_factory=factory)
    assert code == 2
    assert capsys.readouterr().err.strip() == (
        "錯誤：尚未建立索引 sop__heading__fake-ngram-512：請先執行 python -m rag.index --chunking heading")


def test_bad_filter_values_are_refused_with_exit_code_2(capsys, factory, sop_dir):
    run_index(capsys, factory, str(sop_dir))
    code = search_cli.main(["斷針", "--failure", "twf"], index_factory=factory)
    assert code == 2
    assert "related_failure 必須是 TWF、HDF、PWF、OSF、RNF、GENERAL 之一，實際為 'twf'" in capsys.readouterr().err


def test_without_chunking_option_both_commands_follow_sop_chunking(capsys, factory, sop_dir, monkeypatch):
    monkeypatch.setenv("SOP_CHUNKING", "fixed")
    code, out = run_index(capsys, factory, str(sop_dir))
    assert code == 0 and "collection sop__fixed__fake-ngram-512" in out

    assert search_cli.main(["鑽針斷針"], index_factory=factory) == 0
    assert "collection：sop__fixed__fake-ngram-512" in capsys.readouterr().out


def test_an_invalid_sop_chunking_is_a_readable_error(capsys, factory, sop_dir, monkeypatch):
    monkeypatch.setenv("SOP_CHUNKING", "paragraph")
    assert index_cli.main([str(sop_dir)], index_factory=factory) == 2
    assert "SOP_CHUNKING must be one of fixed, heading" in capsys.readouterr().err
