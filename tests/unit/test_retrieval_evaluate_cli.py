"""Spec for the evaluation command (ticket 12):

    python -m rag.evaluate --check
    python -m rag.evaluate [--chunking heading fixed] [--model M ...] [--in-memory]
                           [--min-recall 0.95] [--out FILE] [--update-doc docs/retrieval-eval.md]

main() takes the embedder factory (model name -> Embedder) as a parameter. The default one
turns "fake" into the fake embedding and any other name into an Ollama model; with
--in-memory the indexes live in Qdrant's in-memory mode, so these tests need no container.
The numbers of the fake embedding have no meaning; only the shape of the output is specified.
"""

from pathlib import Path

import pytest

from rag import evaluate as cli
from rag.embedding import EmbeddingError, FakeEmbedder

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = ROOT / "data" / "eval" / "retrieval_questions.yaml"
SOP_DIR = ROOT / "data" / "sop"


def run(capsys, *argv, **kwargs):
    code = cli.main([*argv], **kwargs)
    out, err = capsys.readouterr()
    return code, out, err


# --- --check -----------------------------------------------------------------------------


def test_check_summarizes_the_committed_question_set(capsys):
    code, out, _ = run(capsys, "--check", "--questions", str(QUESTIONS), "--sop-dir", str(SOP_DIR))
    assert code == 0
    assert out.splitlines() == [
        f"題組：{QUESTIONS}",
        "  20 題：直接 6、口語 6、現象 5、困難 3（標準答案涵蓋 DRL-001、EQP-001、EQP-002、EQP-003、QA-001）",
        "  負例 8 題：off_topic 4、near_domain 4（只用於門檻校正，不計入指標）",
        "  口語題待擁有者改寫：6 題（needs_owner_rewrite: true）",
        "格式檢查通過",
    ]


def test_check_lists_every_error_and_exits_1(tmp_path, capsys):
    broken = tmp_path / "q.yaml"
    broken.write_text("questions: []\nnegatives: []\n", encoding="utf-8")
    code, out, _ = run(capsys, "--check", "--questions", str(broken), "--sop-dir", str(SOP_DIR))
    assert code == 1
    assert "  - 題組: 題型數量: 應為 直接 6、口語 6、現象 5、困難 3，實際為 直接 0、口語 0、現象 0、困難 0" in out
    assert "  - 題組: negatives: 至少要有 5 題負例（門檻校正用），實際 0 題" in out


# --- a full run with the fake embedding --------------------------------------------------------


@pytest.fixture
def report(tmp_path, capsys):
    out_file = tmp_path / "eval.md"
    code, out, _ = run(capsys, "--in-memory", "--model", "fake", "--questions", str(QUESTIONS),
                       "--sop-dir", str(SOP_DIR), "--out", str(out_file))
    assert code == 0
    return out, out_file.read_text(encoding="utf-8")


def test_run_prints_the_comparison_threshold_and_where_the_report_is(report, tmp_path):
    out, _ = report
    assert "比較表（以 doc_id 為準）" in out
    assert "| heading | fake-ngram-512（假） | 53 |" in out
    assert "| fixed | fake-ngram-512（假） | 35 |" in out
    assert "最低相似度門檻建議（D33）" in out
    assert out.rstrip().endswith(f"完整報告（含失敗清單）：{tmp_path / 'eval.md'}")


def test_fake_embedding_is_flagged_in_output_and_report(report):
    out, text = report
    warning = "假 embedding（字元 n-gram 雜湊）：分數與排名沒有語意意義，只證明評估流程能跑"
    assert warning in out and warning in text


def test_report_has_every_part(report):
    _, text = report
    for heading in ("# 檢索評估結果", "## 比較表（以 doc_id 為準）", "## 分題型小計（以 doc_id 為準）",
                    "## 最低相似度門檻建議（D33）", "## 失敗清單（正確文件沒有排第 1 的題目）"):
        assert heading in text.splitlines()
    for label in ("直接", "口語", "現象", "困難"):
        assert f"| heading | fake-ngram-512（假） | {label} |" in text


def test_every_failure_shows_the_answer_and_the_actual_top_3(report):
    _, text = report
    failures = text.split("## 失敗清單（正確文件沒有排第 1 的題目）")[1]
    entries = [block for block in failures.split("\n- **")[1:]]
    assert entries, "the fake embedding is expected to miss some questions"
    for entry in entries:
        assert "  - 標準答案：" in entry
        assert "  - 實際前 3 名：1. " in entry and "；3. " in entry


# --- embeddings and options --------------------------------------------------------------------


class StubEmbedder:
    """Fake vectors under another name, not a FakeEmbedder: stands for a real model here."""

    dimension = FakeEmbedder().dimension

    def __init__(self, name):
        self.name = name

    def embed(self, texts):
        return FakeEmbedder().embed(texts)


def stub_factory(model):
    return StubEmbedder(model)


def stub_run(*argv, tmp_path, capsys):
    return run(capsys, "--in-memory", "--chunking", "heading", "--questions", str(QUESTIONS),
               "--sop-dir", str(SOP_DIR), "--out", str(tmp_path / "eval.md"), *argv,
               embedder_factory=stub_factory)


DOC = "# 檢索評估\n\n前言\n\n<!-- retrieval-eval:start -->\n舊的結果\n<!-- retrieval-eval:end -->\n\n## 結論\n\n擁有者寫的結論\n"


def test_update_doc_replaces_only_the_marked_part(tmp_path, capsys):
    doc = tmp_path / "retrieval-eval.md"
    doc.write_text(DOC, encoding="utf-8")
    code, out, _ = stub_run("--model", "granite-embedding:278m", "--update-doc", str(doc),
                            tmp_path=tmp_path, capsys=capsys)
    assert code == 0
    text = doc.read_text(encoding="utf-8")
    assert "舊的結果" not in text
    assert text.startswith("# 檢索評估\n\n前言\n\n<!-- retrieval-eval:start -->\n")
    assert text.endswith("<!-- retrieval-eval:end -->\n\n## 結論\n\n擁有者寫的結論\n")
    assert "#### 比較表（以 doc_id 為準）" in text  # headings moved under the document's own level
    assert "| heading | granite-embedding:278m | 53 |" in text
    assert f"已更新 {doc}" in out


def test_update_doc_refuses_fake_embedding_results(tmp_path, capsys):
    doc = tmp_path / "retrieval-eval.md"
    doc.write_text(DOC, encoding="utf-8")
    code, _, err = run(capsys, "--in-memory", "--chunking", "heading", "--model", "fake",
                       "--questions", str(QUESTIONS), "--sop-dir", str(SOP_DIR),
                       "--out", str(tmp_path / "eval.md"), "--update-doc", str(doc))
    assert code == 2
    assert "假 embedding 的結果不寫進文件" in err
    assert doc.read_text(encoding="utf-8") == DOC


def test_update_doc_needs_the_markers(tmp_path, capsys):
    doc = tmp_path / "retrieval-eval.md"
    doc.write_text("# 沒有標記\n", encoding="utf-8")
    code, _, err = stub_run("--model", "m", "--update-doc", str(doc), tmp_path=tmp_path, capsys=capsys)
    assert code == 2
    assert "<!-- retrieval-eval:start -->" in err


def test_two_models_are_compared_side_by_side(tmp_path, capsys):
    code, out, _ = stub_run("--model", "model-a", "model-b", tmp_path=tmp_path, capsys=capsys)
    assert code == 0
    assert "| heading | model-a | 53 |" in out and "| heading | model-b | 53 |" in out


def test_voyage_is_reserved_but_not_implemented(tmp_path, capsys):
    code, _, err = run(capsys, "--in-memory", "--model", "voyage:voyage-3", "--questions", str(QUESTIONS),
                       "--sop-dir", str(SOP_DIR), "--out", str(tmp_path / "eval.md"))
    assert code == 2
    assert "Voyage" in err and "尚未實作" in err


def test_embedding_errors_are_reported_with_exit_code_2(tmp_path, capsys):
    class Broken(FakeEmbedder):
        def embed(self, texts):
            raise EmbeddingError("無法連線到 Ollama（測試）")

    code, _, err = run(capsys, "--in-memory", "--model", "x", "--questions", str(QUESTIONS),
                       "--sop-dir", str(SOP_DIR), "--out", str(tmp_path / "eval.md"),
                       embedder_factory=lambda model: Broken())
    assert code == 2
    assert "錯誤：無法連線到 Ollama（測試）" in err


def test_default_model_follows_the_settings(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "fake")
    code, out, _ = run(capsys, "--in-memory", "--chunking", "fixed", "--questions", str(QUESTIONS),
                       "--sop-dir", str(SOP_DIR), "--out", str(tmp_path / "eval.md"))
    assert code == 0
    assert "| fixed | fake-ngram-512（假） | 35 |" in out


def test_the_committed_results_document_has_the_markers_once():
    text = (ROOT / "docs" / "retrieval-eval.md").read_text(encoding="utf-8")
    assert text.count(cli.DOC_START) == 1 and text.count(cli.DOC_END) == 1
    assert text.index(cli.DOC_START) < text.index(cli.DOC_END)
