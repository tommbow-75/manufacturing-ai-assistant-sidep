"""Retrieval evaluation (D29, ticket 12): the question set against each chunking x embedding.

    python -m rag.evaluate --check                       # only check the question set
    python -m rag.evaluate                               # heading + fixed, the model of .env
    python -m rag.evaluate --model granite-embedding:278m --chunking heading fixed
    python -m rag.evaluate --in-memory                   # Qdrant's in-memory mode: no Qdrant needed
    python -m rag.evaluate --update-doc docs/retrieval-eval.md   # also paste the results there

For every combination it (re)builds the index (SopIndex.index is idempotent: an existing index
of ticket 11 is reused, only changes are embedded), asks every question, ranks ALL chunks, and
keeps the rank of the first chunk of the right document (and of the right section), the top
chunks and the scores. Output: a comparison table (Hit@1, Hit@3, MRR@5, per question type), a
threshold suggestion for search_sop (D33, rag.calibration) and the failure list (every
question whose first chunk is not from the right document), written to a Markdown report
under reports/ (not in git).

Embeddings (--model, several allowed): an Ollama model name; "fake" for the character n-gram
fake embedding (scores have no meaning: flow checks and cloud demos only). arctic-embed2 is
not compared by default (ADR-001, docs/embedding-research.md); adding it is the owner's call
at the D24 checkpoint: --model granite-embedding:278m snowflake-arctic-embed2:568m. Voyage AI
(optional cloud baseline) is not implemented: "voyage:<model>" is reserved and refused.

Exit code 0 = done, 1 = the question set fails the check, 2 = Qdrant / Ollama / option error.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from qdrant_client import QdrantClient

from common.config import load_rag_settings
from rag.calibration import DEFAULT_MIN_RECALL, ThresholdSuggestion, suggest_threshold
from rag.chunking import CHUNKERS
from rag.embedding import Embedder, EmbeddingError, FakeEmbedder, OllamaEmbedder
from rag.metrics import DEFAULT_CUTOFF, Metrics, first_relevant_rank, summarize
from rag.questions import (DEFAULT_QUESTIONS, QUESTION_TYPES, Negative, Question, QuestionSet,
                           QuestionSetError, load_questions)
from rag.sop_check import check_file, sop_files
from rag.store import Hit, SopIndex, VectorStoreError

DEFAULT_SOP_DIR = "data/sop"
FAKE_MODEL = "fake"


@dataclass(frozen=True)
class QuestionResult:
    question: Question
    doc_rank: int | None           # place of the first chunk of the right document (all chunks ranked)
    section_rank: int | None       # ... of the right document AND an expected section
    answer_score: float | None     # best score of a chunk of the right document
    top: tuple[Hit, ...]           # the first top_k chunks, for the failure analysis


@dataclass(frozen=True)
class NegativeResult:
    negative: Negative
    top: tuple[Hit, ...]

    @property
    def best_score(self) -> float:
        return self.top[0].score


@dataclass(frozen=True)
class EvalResult:
    chunking: str
    embedding: str
    fake: bool                     # the fake embedding: the numbers have no meaning
    collection: str
    n_chunks: int
    top_k: int                     # chunks shown per question; also the MRR cutoff
    questions: tuple[QuestionResult, ...]
    negatives: tuple[NegativeResult, ...]

    def metrics(self, level: str = "doc", type: str | None = None) -> Metrics | None:
        """Hit@1, Hit@3, MRR@top_k; level "doc" (main) or "section"; None if no question of `type`."""
        if level not in ("doc", "section"):
            raise ValueError(f"level 必須是 doc 或 section，實際為 {level!r}")
        chosen = [r for r in self.questions if type is None or r.question.type == type]
        if not chosen:
            return None
        return summarize([r.doc_rank if level == "doc" else r.section_rank for r in chosen], cutoff=self.top_k)

    def failures(self) -> list[QuestionResult]:
        return [r for r in self.questions if r.doc_rank != 1]

    def scored_questions(self) -> list[QuestionResult]:
        """Questions whose document is in the index (the others have no score to calibrate with)."""
        return [r for r in self.questions if r.answer_score is not None]

    def positive_scores(self) -> list[float]:
        return [r.answer_score for r in self.scored_questions()]

    def negative_scores(self) -> list[float]:
        return [r.best_score for r in self.negatives]

    def threshold(self, min_recall: float = DEFAULT_MIN_RECALL) -> ThresholdSuggestion:
        return suggest_threshold(self.positive_scores(), self.negative_scores(), min_recall=min_recall)


def evaluate(question_set: QuestionSet, index: SopIndex, *, top_k: int = DEFAULT_CUTOFF) -> EvalResult:
    """Ask every question of the set; the index must already be built."""
    depth = max(index.count(), 1)  # rank every chunk, so a miss still has a rank and a score
    results = []
    for q in question_set.questions:
        hits = index.search(q.text, top_k=depth)
        answer = [h.score for h in hits if h.doc_id == q.doc_id]
        results.append(QuestionResult(
            question=q,
            doc_rank=first_relevant_rank(hits, q.doc_id),
            section_rank=first_relevant_rank(hits, q.doc_id, sections=q.sections),
            answer_score=max(answer) if answer else None,
            top=tuple(hits[:top_k]),
        ))
    negatives = tuple(NegativeResult(n, tuple(index.search(n.text, top_k=top_k))) for n in question_set.negatives)
    return EvalResult(
        chunking=index.chunking, embedding=index.embedder.name, fake=isinstance(index.embedder, FakeEmbedder),
        collection=index.collection, n_chunks=index.count(), top_k=top_k,
        questions=tuple(results), negatives=negatives,
    )


# --- report ---------------------------------------------------------------------------------

FAKE_WARNING = ("假 embedding（字元 n-gram 雜湊）：分數與排名沒有語意意義，只證明評估流程能跑；"
                "不可當成選模型、選切塊或定門檻的依據")
DOC_START = "<!-- retrieval-eval:start -->"
DOC_END = "<!-- retrieval-eval:end -->"


def _label(result: EvalResult) -> str:
    return f"{result.embedding}（假）" if result.fake else result.embedding


def _share(value: float, n: int) -> str:
    return f"{round(value * n)}/{n}（{value:.2f}）"


def _metric_cells(m: Metrics) -> list[str]:
    return [_share(m.hit_at_1, m.n), _share(m.hit_at_3, m.n), f"{m.mrr:.3f}"]


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header),
            *("| " + " | ".join(row) + " |" for row in rows)]


def _spread(values: list[float]) -> str:
    return f"{min(values):.4f}／{statistics.median(values):.4f}／{max(values):.4f}"


def _chunk(hit: Hit) -> str:
    return f"{hit.doc_id} > {'、'.join(hit.sections)}"


def _rank_text(rank: int | None, top_k: int, what: str) -> str:
    if rank is None:
        return f"{what}沒有被檢索到"
    return f"{what}第 {rank} 名" + (f"（不在前 {top_k} 段）" if rank > top_k else "")


def _summary_parts(results: Sequence[EvalResult], min_recall: float, h: str) -> list[str]:
    """The comparison, per-type and threshold tables: printed and written to the report."""
    top_k = results[0].top_k
    lines = [f"{h}## 比較表（以 doc_id 為準）", ""]
    lines += _table(
        ["切塊", "embedding", "段數", "Hit@1", "Hit@3", f"MRR@{top_k}", "章節 Hit@1", "章節 Hit@3", f"章節 MRR@{top_k}"],
        [[r.chunking, _label(r), str(r.n_chunks), *_metric_cells(r.metrics()), *_metric_cells(r.metrics("section"))]
         for r in results])
    lines += ["", f"{h}## 分題型小計（以 doc_id 為準）", ""]
    lines += _table(["切塊", "embedding", "題型", "題數", "Hit@1", "Hit@3", f"MRR@{top_k}"], [
        [r.chunking, _label(r), label, str(m.n), *_metric_cells(m)]
        for r in results for t, label in QUESTION_TYPES.items() if (m := r.metrics(type=t)) is not None])
    lines += ["", f"{h}## 最低相似度門檻建議（D33）", "",
              f"規則（rag/calibration.py）：正例＝每題正確文件的最佳段落分數，負例＝每題負例的最高分；"
              f"在保留至少 {min_recall:.0%} 正例的門檻中，選負例拒絕最多的，再取它與下一個較低分數的中點。"
              "段落分數 ≥ 門檻才回傳。建議門檻已四捨五入到「不改變任何一題結果」的最少位數，可直接填入 `.env` 的 "
              "`SOP_MIN_SCORE`（只對該模型有效）。", ""]
    rows = []
    for r in results:
        s = r.threshold(min_recall)
        rows.append([r.chunking, _label(r), f"{s.rounded:.{s.decimals}f}", f"{s.positives_kept}/{s.n_positive}",
                     f"{s.negatives_rejected}/{s.n_negative}", _spread(r.positive_scores()),
                     _spread(r.negative_scores()), "分開" if s.separable else "重疊"])
    lines += _table(["切塊", "embedding", "建議門檻", "正例保留", "負例拒絕", "正例分數（最低／中位數／最高）",
                     "負例最高分（最低／中位數／最高）", "分佈"], rows)
    return lines


def _threshold_details(result: EvalResult, min_recall: float) -> list[str]:
    s = result.threshold(min_recall)
    d = max(4, s.decimals)  # enough decimals to see which side of the threshold a score is on
    scored = result.scored_questions()
    dropped = [f"{scored[i].question.id}（{scored[i].answer_score:.{d}f}）" for i in s.dropped_positives]
    passed = [f"{result.negatives[i].negative.id}（{result.negatives[i].best_score:.{d}f}，"
              f"{_chunk(result.negatives[i].top[0])}）" for i in s.passed_negatives]
    return [f"- **{result.chunking} × {_label(result)}**：門檻 {s.rounded:.{s.decimals}f}；"
            f"被擋掉的正例：{'、'.join(dropped) or '無'}；仍會通過的負例：{'、'.join(passed) or '無'}"]


def _failure_lines(result: EvalResult, h: str) -> list[str]:
    failures = result.failures()
    lines = [f"{h}### {result.chunking} × {_label(result)}：{len(failures)} 題", ""]
    for r in failures:
        q = r.question
        top3 = "；".join(f"{i}. {hit.score:.4f} {_chunk(hit)}" for i, hit in enumerate(r.top[:3], start=1))
        score = f"；正確文件最高分 {r.answer_score:.4f}" if r.answer_score is not None else ""
        lines += [
            f"- **{q.id}**（{q.type_label}）{q.text}",
            f"  - 標準答案：{q.doc_id}（{'、'.join(q.sections)}）；{_rank_text(r.doc_rank, result.top_k, '正確文件')}、"
            f"{_rank_text(r.section_rank, result.top_k, '應命中章節')}{score}",
            f"  - 實際前 3 名：{top3}",
        ]
    if not failures:
        lines.append("（沒有失敗的題目）")
    return lines + [""]


def render_report(results: Sequence[EvalResult], question_set: QuestionSet, *, questions_path: str,
                  sop_dir: str, n_docs: int, min_recall: float, generated_at: datetime, level: int = 1) -> str:
    """The whole report as Markdown; level = the heading level of its title (1 for a file)."""
    h = "#" * (level - 1)
    counts = "、".join(f"{label} {sum(q.type == t for q in question_set.questions)}"
                       for t, label in QUESTION_TYPES.items())
    top_k = results[0].top_k
    lines = [
        f"{h}# 檢索評估結果", "",
        f"- 產生時間：{generated_at:%Y-%m-%d %H:%M}（`python -m rag.evaluate`）",
        f"- 題組：`{questions_path}`，{len(question_set.questions)} 題（{counts}），負例 {len(question_set.negatives)} 題"
        + (f"；口語題待擁有者改寫 {question_set.pending_rewrite} 題（仍是 Claude 的初稿）"
           if question_set.pending_rewrite else ""),
        f"- SOP：`{sop_dir}`（{n_docs} 份）",
        f"- 名次：每題對全部段落排序，取「第一個屬於正確文件的段落」的名次（同一文件多段只算第一段，其他文件的段落各佔一個名次）；"
        f"MRR 只計前 {top_k} 名（search_sop 回傳 {top_k} 段，D33）。章節欄＝正確文件且章節為應命中章節之一。",
    ]
    if any(r.fake for r in results):
        lines += ["", f"> ⚠️ **{FAKE_WARNING}**。"]
    lines += [""] + _summary_parts(results, min_recall, h) + [""]
    lines += [line for r in results for line in _threshold_details(r, min_recall)]
    lines += ["", f"{h}## 失敗清單（正確文件沒有排第 1 的題目）", ""]
    lines += [line for r in results for line in _failure_lines(r, h)]
    return "\n".join(lines).rstrip() + "\n"


def update_doc(path: Path, section: str) -> None:
    """Replace what is between the two markers of `path` with `section`."""
    text = path.read_text(encoding="utf-8")
    start, end = text.find(DOC_START), text.find(DOC_END)
    if start < 0 or end < start:
        raise ValueError(f"{path} 裡找不到 {DOC_START} 與 {DOC_END} 兩行標記，不知道要寫在哪裡")
    path.write_text(text[:start + len(DOC_START)] + "\n" + section + text[end:], encoding="utf-8")


# --- command line --------------------------------------------------------------------------


def make_embedder_for(model: str) -> Embedder:
    """'fake' -> the fake embedding; 'voyage:<model>' -> refused (optional, not built); else Ollama."""
    if model == FAKE_MODEL:
        return FakeEmbedder()
    if model.startswith("voyage:"):
        raise ValueError("Voyage AI 雲端對照尚未實作（D24 選做）：需要 VOYAGE_API_KEY（只放環境變數）"
                         "與一個 Embedder 實作，見 docs/retrieval-eval.md")
    return OllamaEmbedder(load_rag_settings().ollama_base_url, model)


def _print_check(question_set: QuestionSet, path: str) -> None:
    counts = "、".join(f"{label} {sum(q.type == t for q in question_set.questions)}"
                       for t, label in QUESTION_TYPES.items())
    kinds = {}
    for n in question_set.negatives:
        kinds[n.kind or "未分類"] = kinds.get(n.kind or "未分類", 0) + 1
    print(f"題組：{path}")
    print(f"  {len(question_set.questions)} 題：{counts}"
          f"（標準答案涵蓋 {'、'.join(sorted({q.doc_id for q in question_set.questions}))}）")
    print(f"  負例 {len(question_set.negatives)} 題：{'、'.join(f'{k} {v}' for k, v in kinds.items())}"
          "（只用於門檻校正，不計入指標）")
    print(f"  口語題待擁有者改寫：{question_set.pending_rewrite} 題（needs_owner_rewrite: true）")


def main(argv: Sequence[str] | None = None,
         embedder_factory: Callable[[str], Embedder] = make_embedder_for) -> int:
    parser = argparse.ArgumentParser(prog="python -m rag.evaluate", description="Evaluate SOP retrieval.")
    parser.add_argument("--questions", default=DEFAULT_QUESTIONS)
    parser.add_argument("--sop-dir", default=DEFAULT_SOP_DIR)
    parser.add_argument("--check", action="store_true", help="only check the question set")
    parser.add_argument("--chunking", nargs="+", choices=list(CHUNKERS), default=list(CHUNKERS))
    parser.add_argument("--model", nargs="+", help="Ollama model names, or 'fake' (default: .env)")
    parser.add_argument("--top-k", type=int, default=DEFAULT_CUTOFF, help="chunks shown per question; MRR cutoff")
    parser.add_argument("--min-recall", type=float, default=DEFAULT_MIN_RECALL,
                        help="share of the evaluation questions the threshold must keep")
    parser.add_argument("--in-memory", action="store_true", help="Qdrant in-memory mode instead of QDRANT_URL")
    parser.add_argument("--out", help="report file (default: reports/retrieval-eval-<time>.md)")
    parser.add_argument("--update-doc", help="also write the results between the markers of this file")
    args = parser.parse_args(argv)

    try:
        question_set = load_questions(args.questions, args.sop_dir)
    except QuestionSetError as exc:
        print(f"題組：{args.questions}")
        print("\n".join(f"  - {error}" for error in exc.errors))
        print("格式檢查不通過")
        return 1
    if args.check:
        _print_check(question_set, args.questions)
        print("格式檢查通過")
        return 0
    files = sop_files(args.sop_dir)
    errors = [error for path in files for error in check_file(path)]
    if errors:
        print("SOP 格式檢查不通過：\n" + "\n".join(f"  - {e}" for e in errors) + "\n請先修正（python -m rag.sop_check）")
        return 1

    settings = load_rag_settings()
    models = args.model or [FAKE_MODEL if settings.embedding_provider == "fake" else settings.embedding_model]
    if not 0 < args.min_recall <= 1 or args.top_k < 1:
        print("錯誤：--min-recall 必須在 0～1 之間（不含 0），--top-k 至少為 1", file=sys.stderr)
        return 2
    results: list[EvalResult] = []
    try:
        for model in models:
            embedder = embedder_factory(model)
            if args.update_doc and isinstance(embedder, FakeEmbedder):
                raise ValueError("假 embedding 的結果不寫進文件（分數沒有語意意義）；--update-doc 只用於真實模型")
            for chunking in args.chunking:
                client = (QdrantClient(":memory:") if args.in_memory
                          else QdrantClient(url=settings.qdrant_url, timeout=30, check_compatibility=False))
                index = SopIndex(client, embedder, chunking=chunking)
                print(f"評估 {chunking} × {embedder.name}：建立／更新索引 {index.collection}，"
                      f"{len(question_set.questions)} 題＋負例 {len(question_set.negatives)} 題…", flush=True)
                index.index(files)
                results.append(evaluate(question_set, index, top_k=args.top_k))
    except (VectorStoreError, EmbeddingError, ValueError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 2

    now = datetime.now()
    common = dict(questions_path=args.questions, sop_dir=args.sop_dir, n_docs=len(files),
                  min_recall=args.min_recall, generated_at=now)
    out = Path(args.out or f"reports/retrieval-eval-{now:%Y%m%d-%H%M%S}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_report(results, question_set, **common), encoding="utf-8")

    print()
    if any(r.fake for r in results):
        print(f"⚠️ {FAKE_WARNING}\n")
    print("\n".join(_summary_parts(results, args.min_recall, "")))
    print()
    for r in results:
        print(f"{r.chunking} × {_label(r)}：失敗 {len(r.failures())} 題（正確文件沒有排第 1）")
    if args.update_doc:
        try:
            update_doc(Path(args.update_doc), render_report(results, question_set, level=3, **common))
        except (OSError, ValueError) as exc:
            print(f"錯誤：{exc}", file=sys.stderr)
            return 2
        print(f"已更新 {args.update_doc}（兩行標記之間的內容）")
    print(f"完整報告（含失敗清單）：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
