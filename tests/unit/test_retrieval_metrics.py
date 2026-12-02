"""Spec for the retrieval metrics (D29): pure functions, checked on small hand-worked examples.

    first_relevant_rank(ranking, doc_id, sections=None) -> 1-based rank or None
    reciprocal_rank(rank, cutoff=5) -> 1/rank, or 0 when missed or ranked below the cutoff
    summarize(ranks, cutoff=5) -> Metrics(n, hit_at_1, hit_at_3, mrr)

A ranking is the list of retrieved chunks, best first; each has a doc_id and the sections it
covers. The rank is the position of the FIRST chunk that counts as correct. So several correct
chunks are counted once (no extra credit), and chunks of other documents above it push it down:
that is what the LLM sees in the top 5 chunks of search_sop.
"""

from collections import namedtuple

import pytest

from rag.metrics import Metrics, first_relevant_rank, reciprocal_rank, summarize

R = namedtuple("R", "doc_id sections")


def ranking(*items):
    """ranking("DRL-001:異常處理", "EQP-003:作業步驟", ...) -> [R, R, ...]"""
    return [R(item.split(":")[0], tuple(item.split(":")[1].split("+"))) for item in items]


# --- rank of the first correct chunk -----------------------------------------------------


def test_rank_is_the_position_of_the_first_chunk_of_the_right_document():
    ranked = ranking("EQP-003:作業步驟", "DRL-001:異常處理", "DRL-001:作業步驟")
    assert first_relevant_rank(ranked, "DRL-001") == 2


def test_several_chunks_of_the_right_document_count_once():
    ranked = ranking("DRL-001:異常處理", "DRL-001:作業步驟", "DRL-001:名詞定義")
    assert first_relevant_rank(ranked, "DRL-001") == 1


def test_chunks_of_other_documents_each_take_a_place():
    # Not de-duplicated by document: three EQP-003 chunks push DRL-001 to place 4, as in
    # the 5 chunks search_sop would hand to the LLM.
    ranked = ranking("EQP-003:目的", "EQP-003:作業步驟", "EQP-003:異常處理", "DRL-001:異常處理")
    assert first_relevant_rank(ranked, "DRL-001") == 4


def test_document_never_retrieved_has_no_rank():
    assert first_relevant_rank(ranking("EQP-001:目的", "EQP-002:目的"), "DRL-001") is None
    assert first_relevant_rank([], "DRL-001") is None


def test_section_level_needs_the_right_document_and_one_of_the_expected_sections():
    ranked = ranking("DRL-001:作業步驟", "EQP-002:異常處理", "DRL-001:異常處理")
    assert first_relevant_rank(ranked, "DRL-001", sections=["異常處理"]) == 3
    assert first_relevant_rank(ranked, "DRL-001", sections=["名詞定義", "作業步驟"]) == 1
    assert first_relevant_rank(ranked, "DRL-001", sections=["目的"]) is None


def test_a_fixed_length_chunk_spanning_two_sections_counts_for_either():
    ranked = ranking("EQP-001:名詞定義", "DRL-001:作業步驟+異常處理")
    assert first_relevant_rank(ranked, "DRL-001", sections=["異常處理"]) == 2


# --- reciprocal rank ---------------------------------------------------------------------


@pytest.mark.parametrize("rank, expected", [(1, 1.0), (2, 0.5), (4, 0.25), (5, 0.2)])
def test_reciprocal_rank_is_one_over_the_rank(rank, expected):
    assert reciprocal_rank(rank) == expected


def test_missed_or_below_the_cutoff_scores_zero():
    assert reciprocal_rank(None) == 0.0
    assert reciprocal_rank(6) == 0.0                 # cutoff 5: the 5 chunks of search_sop (D33)
    assert reciprocal_rank(6, cutoff=10) == pytest.approx(1 / 6)


# --- summary over the questions ------------------------------------------------------------


def test_summary_of_four_questions_worked_by_hand():
    # ranks 1, 3, missed, 2:
    #   Hit@1 = 1 of 4 = 0.25;  Hit@3 = 3 of 4 = 0.75
    #   MRR = (1 + 1/3 + 0 + 1/2) / 4 = (6/6 + 2/6 + 3/6) / 4 = (11/6) / 4 = 11/24 = 0.458333...
    m = summarize([1, 3, None, 2])
    assert (m.n, m.hit_at_1, m.hit_at_3) == (4, 0.25, 0.75)
    assert m.mrr == pytest.approx(11 / 24)


def test_rank_below_the_cutoff_is_not_a_hit_and_adds_nothing_to_mrr():
    # ranks 1 and 7 with cutoff 5: Hit@3 = 1/2, MRR = (1 + 0) / 2 = 0.5
    assert summarize([1, 7]) == Metrics(n=2, hit_at_1=0.5, hit_at_3=0.5, mrr=0.5)


def test_nothing_found_at_all_is_all_zero():
    assert summarize([None, None, None]) == Metrics(n=3, hit_at_1=0.0, hit_at_3=0.0, mrr=0.0)


def test_summary_of_no_questions_is_refused():
    with pytest.raises(ValueError, match="至少要有一題"):
        summarize([])
