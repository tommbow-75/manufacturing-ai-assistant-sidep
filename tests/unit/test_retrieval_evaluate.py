"""Spec for running the evaluation (ticket 12): the question set against a real SopIndex.

    result = evaluate(question_set, index, top_k=5) -> EvalResult
    result.metrics(level="doc"|"section", type=None) -> Metrics
    result.questions[i].doc_rank / .section_rank / .top / .answer_score
    result.positive_scores(), result.negative_scores(), result.threshold(min_recall)
    result.failures() -> questions whose first chunk is not from the right document

This wires real pieces together (chunking, SopIndex, Qdrant's in-memory mode) with a stand-in
for the embedding model only: KeywordEmbedder counts 3 keywords plus a constant 1, so every
cosine below can be worked out by hand (Qdrant normalizes the vectors; cosine = dot / norms).
"""

import math

import pytest
from qdrant_client import QdrantClient

from rag.evaluate import evaluate
from rag.questions import Negative, Question, QuestionSet
from rag.store import SopIndex

KEYWORDS = ("斷針", "冷卻", "管制圖")


class KeywordEmbedder:
    """[count of 斷針, count of 冷卻, count of 管制圖, 1]: a model with a 4-word vocabulary."""

    name = "keyword-stub"
    dimension = 4

    def embed(self, texts):
        return [[float(t.count(k)) for k in KEYWORDS] + [1.0] for t in texts]


def sop(doc_id, title, sections):
    body = "\n\n".join(f"## {name}\n\n{text}" for name, text in sections)
    return (f"---\ndoc_id: {doc_id}\ntitle: {title}\nprocess: equipment\nrelated_failures: [GENERAL]\n"
            f'version: "1.0"\n---\n\n{body}\n')


# Chunk vectors (heading chunking: one chunk per section; titles contain no keyword):
#   A0 DRL-901 目的      「預防斷針。」                         [1, 0, 0, 1]  |A0| = √2
#   A1 DRL-901 異常處理  「斷針時停機換針，斷針後檢查。」       [2, 0, 0, 1]  |A1| = √5
#   B0 EQP-901 目的      「預防冷卻不足。」                     [0, 1, 0, 1]  |B0| = √2
#   B1 EQP-901 異常處理  「冷卻不足時補充冷卻水，斷針看 DRL。」  [1, 2, 0, 1]  |B1| = √6
#   C0 QA-901  目的      「管制圖、管制圖與管制圖。」           [0, 0, 3, 1]  |C0| = √10
DOCS = {
    "DRL-901": sop("DRL-901", "鑽孔測試", [("目的", "預防斷針。"), ("異常處理", "斷針時停機換針，斷針後檢查。")]),
    "EQP-901": sop("EQP-901", "設備測試", [("目的", "預防冷卻不足。"), ("異常處理", "冷卻不足時補充冷卻水，斷針看 DRL。")]),
    "QA-901": sop("QA-901", "品質測試", [("目的", "管制圖、管制圖與管制圖。")]),
}

QUESTIONS = QuestionSet(
    questions=(
        # q = [1,0,0,1]: A0 2/(√2·√2) = 1.0; A1 3/(√2·√5) = 0.9487; B1 2/(√2·√6) = 0.5774;
        #   B0 1/2 = 0.5; C0 1/(√2·√10) = 0.2236  -> DRL-901 1st; its 異常處理 2nd
        Question("Q1", "direct", "斷針怎麼辦", "DRL-901", ("異常處理",)),
        # q = [0,1,0,1]: B0 1.0; B1 3/(√2·√6) = 0.8660; A0 0.5; A1 1/(√2·√5) = 0.3162; C0 0.2236
        #   -> the answer DRL-901 is only 3rd (a planted miss); its 異常處理 4th
        Question("Q2", "colloquial", "冷卻不夠", "DRL-901", ("異常處理",), needs_owner_rewrite=True),
        # q = [0,0,1,1]: C0 4/(√2·√10) = 0.8944 -> QA-901 目的 1st
        Question("Q3", "symptom", "管制圖", "QA-901", ("目的",)),
    ),
    # q = [0,0,0,1]: A0 and B0 1/√2 = 0.7071 are its best chunks
    negatives=(Negative("N1", "員工餐廳"),),
)


@pytest.fixture
def sop_paths(tmp_path):
    paths = []
    for doc_id, text in DOCS.items():
        path = tmp_path / f"{doc_id}.md"
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    return paths


def build(sop_paths, chunking="heading"):
    index = SopIndex(QdrantClient(":memory:"), KeywordEmbedder(), chunking=chunking)
    index.index(sop_paths)
    return index


@pytest.fixture
def result(sop_paths):
    return evaluate(QUESTIONS, build(sop_paths))


def test_each_question_gets_the_rank_of_its_document_and_of_its_section(result):
    ranks = [(r.question.id, r.doc_rank, r.section_rank) for r in result.questions]
    assert ranks == [("Q1", 1, 2), ("Q2", 3, 4), ("Q3", 1, 1)]


def test_document_level_metrics_worked_by_hand(result):
    # doc ranks 1, 3, 1: Hit@1 = 2/3, Hit@3 = 3/3, MRR = (1 + 1/3 + 1) / 3 = 7/9
    m = result.metrics()
    assert (m.n, m.hit_at_1, m.hit_at_3) == (3, pytest.approx(2 / 3), 1.0)
    assert m.mrr == pytest.approx(7 / 9)


def test_section_level_metrics_worked_by_hand(result):
    # section ranks 2, 4, 1: Hit@1 = 1/3, Hit@3 = 2/3, MRR = (1/2 + 1/4 + 1) / 3 = 7/12
    m = result.metrics(level="section")
    assert (m.hit_at_1, m.hit_at_3, m.mrr) == (pytest.approx(1 / 3), pytest.approx(2 / 3), pytest.approx(7 / 12))


def test_metrics_per_question_type(result):
    assert result.metrics(type="colloquial").hit_at_1 == 0.0
    assert result.metrics(type="direct").hit_at_1 == 1.0
    assert result.metrics(type="hard") is None  # no question of that type in this set


def test_the_top_chunks_are_kept_for_the_failure_analysis(result):
    top = [(h.doc_id, h.sections, round(h.score, 4)) for h in result.questions[1].top[:3]]
    assert top == [("EQP-901", ("目的",), 1.0), ("EQP-901", ("異常處理",), 0.866), ("DRL-901", ("目的",), 0.5)]
    assert len(result.questions[0].top) == 5  # top_k chunks, here every chunk of the index


def test_failures_are_the_questions_not_answered_first(result):
    assert [r.question.id for r in result.failures()] == ["Q2"]


def test_scores_for_the_threshold(result):
    # positives: best score of a chunk of the right document; negatives: best score of any chunk
    assert result.positive_scores() == pytest.approx([1.0, 0.5, 0.8944], abs=1e-4)
    assert result.negative_scores() == pytest.approx([1 / math.sqrt(2)], abs=1e-4)


def test_threshold_from_the_question_scores(result):
    # min_recall 0.6 x 3 = 1.8 -> keep 2 -> the 2nd best positive 0.8944; the next lower score is
    # the negative 0.7071 -> (0.8944 + 0.7071) / 2 = 0.8008; drops Q2 (0.5), rejects N1.
    s = result.threshold(min_recall=0.6)
    assert s.threshold == pytest.approx(0.8008, abs=1e-4)
    assert (s.positives_kept, s.negatives_rejected, s.dropped_positives) == (2, 1, (1,))


def test_the_result_says_what_was_evaluated(result):
    assert (result.chunking, result.embedding, result.fake, result.n_chunks, result.top_k) == (
        "heading", "keyword-stub", False, 5, 5)


def test_fixed_length_chunks_spanning_both_sections_hit_the_section_with_the_document(sop_paths):
    # Each small SOP is one fixed-length chunk covering all its sections.
    fixed = evaluate(QUESTIONS, build(sop_paths, chunking="fixed"))
    assert [(r.doc_rank, r.section_rank) for r in fixed.questions][0] == (1, 1)
    assert fixed.n_chunks == 3


def test_a_question_whose_document_is_not_indexed_is_a_miss(sop_paths):
    index = build([p for p in sop_paths if p.stem != "QA-901"])
    r = evaluate(QUESTIONS, index).questions[2]
    assert (r.doc_rank, r.section_rank, r.answer_score) == (None, None, None)
