"""Retrieval metrics (D29): Hit@1, Hit@3 and MRR over the question set. Pure functions.

    rank = first_relevant_rank(hits, "DRL-001")                       # document level (main)
    rank = first_relevant_rank(hits, "DRL-001", sections=["異常處理"])  # document + section
    summarize([rank, ...]) -> Metrics(n, hit_at_1, hit_at_3, mrr)

The rank of a question is the 1-based position of the FIRST retrieved chunk that counts as
correct; None when no retrieved chunk does.
- Several chunks of the right document: only the first counts (no extra credit for the others).
- Chunks are NOT merged by document: chunks of other documents above the first correct one each
  take a place. The ranking is what search_sop hands to the LLM (its 5 best chunks, D33), so
  "DRL-001 is 4th" means the LLM reads three other chunks first. Merging by document would also
  make Hit@3 nearly free here: with 5 SOPs, any 3 distinct documents cover 60% of them.
- Section level: the right document AND at least one of the expected sections. A fixed-length
  chunk can cover two sections; it counts when either is expected.

MRR is cut at `cutoff` (default 5, MRR@5): a first correct chunk below the 5th place is
invisible to the LLM and scores 0, the same as never found.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Protocol

DEFAULT_CUTOFF = 5  # D33: search_sop returns 5 chunks


class RankedChunk(Protocol):
    doc_id: str
    sections: Sequence[str]


@dataclass(frozen=True)
class Metrics:
    n: int            # questions
    hit_at_1: float   # share of questions whose first chunk is correct
    hit_at_3: float   # share with a correct chunk among the first 3
    mrr: float        # mean of 1/rank (0 when missed or below the cutoff)


def first_relevant_rank(ranking: Sequence[RankedChunk], doc_id: str,
                        sections: Collection[str] | None = None) -> int | None:
    for rank, chunk in enumerate(ranking, start=1):
        if chunk.doc_id != doc_id:
            continue
        if sections is None or any(name in sections for name in chunk.sections):
            return rank
    return None


def reciprocal_rank(rank: int | None, cutoff: int = DEFAULT_CUTOFF) -> float:
    if rank is None or rank > cutoff:
        return 0.0
    return 1 / rank


def summarize(ranks: Sequence[int | None], cutoff: int = DEFAULT_CUTOFF) -> Metrics:
    if not ranks:
        raise ValueError("計算指標至少要有一題")
    n = len(ranks)
    return Metrics(
        n=n,
        hit_at_1=sum(r is not None and r <= 1 for r in ranks) / n,
        hit_at_3=sum(r is not None and r <= min(3, cutoff) for r in ranks) / n,
        mrr=sum(reciprocal_rank(r, cutoff) for r in ranks) / n,
    )
