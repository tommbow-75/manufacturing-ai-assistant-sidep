"""Calibrate the minimum similarity score of search_sop (D33) from the evaluation questions.

    suggest_threshold(positive, negative, min_recall=0.95) -> ThresholdSuggestion

- positive: one score per evaluation question, the best score of a chunk of its correct document
  (what must get through the threshold for the answer to reach the LLM);
- negative: one score per off-topic question, its best score of any chunk (if that passes, the
  tool returns something for a question the SOPs cannot answer).
A chunk is kept when score >= threshold.

The rule, chosen because the two mistakes do not cost the same and the samples are small:
1. Keep at least `min_recall` of the positives (default 95%: with 20 questions, at most 1 may be
   lost). The strictest such threshold is t* = the ceil(min_recall x n)-th highest positive.
2. Rejection of negatives only grows as the threshold rises, so t* also rejects the most
   negatives among all thresholds meeting rule 1.
3. Any threshold between t* and the next lower score seen (positive or negative) keeps and
   rejects exactly the same questions; take the midpoint, so a question scoring a little
   differently next time does not flip. With fully separated scores and min_recall 1.0 this is
   the midpoint between the lowest positive and the highest negative.
4. `rounded` is the midpoint with the fewest decimals (2 to 6) that still lies in that
   interval: the number to copy into SOP_MIN_SCORE, short and with the same decisions.
When the distributions overlap, the result lists which positives are dropped and which
negatives still pass: those are the cases to read in the failure analysis. The alternative,
the crossing point that balances both error rates, treats both mistakes as equally bad and
moves a lot with a handful of questions; it is not used.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

DEFAULT_MIN_RECALL = 0.95
MAX_DECIMALS = 6


@dataclass(frozen=True)
class ThresholdSuggestion:
    threshold: float                       # the exact midpoint
    rounded: float                         # the value to copy: same decisions, fewest decimals
    decimals: int
    min_recall: float
    n_positive: int
    n_negative: int
    positives_kept: int
    negatives_rejected: int
    separable: bool                        # every positive scores above every negative
    dropped_positives: tuple[int, ...]     # indexes into `positive` below the threshold
    passed_negatives: tuple[int, ...]      # indexes into `negative` at or above it

    @property
    def recall(self) -> float:
        """Share of positives kept (正例保留率)."""
        return self.positives_kept / self.n_positive

    @property
    def rejection(self) -> float:
        """Share of negatives rejected (負例拒絕率)."""
        return self.negatives_rejected / self.n_negative


def suggest_threshold(positive: Sequence[float], negative: Sequence[float], *,
                      min_recall: float = DEFAULT_MIN_RECALL) -> ThresholdSuggestion:
    if not positive:
        raise ValueError("沒有正例分數，無法校正門檻")
    if not negative:
        raise ValueError("沒有負例分數，無法校正門檻：要知道「無關的問題」會拿到多高的分數")
    if not 0 < min_recall <= 1:
        raise ValueError(f"min_recall 必須大於 0 且不超過 1，實際為 {min_recall}")

    must_keep = math.ceil(min_recall * len(positive) - 1e-9)  # 0.9 x 10 is 9, not 9.000...1
    strictest = sorted(positive, reverse=True)[must_keep - 1]
    lower = [score for score in [*positive, *negative] if score < strictest]
    threshold = (strictest + max(lower)) / 2 if lower else strictest
    floor = max(lower) if lower else float("-inf")
    rounded, decimals = threshold, MAX_DECIMALS
    for digits in range(2, MAX_DECIMALS + 1):
        if floor < round(threshold, digits) <= strictest:
            rounded, decimals = round(threshold, digits), digits
            break

    dropped = tuple(i for i, score in enumerate(positive) if score < threshold)
    passed = tuple(i for i, score in enumerate(negative) if score >= threshold)
    return ThresholdSuggestion(
        threshold=threshold, rounded=rounded, decimals=decimals, min_recall=min_recall,
        n_positive=len(positive), n_negative=len(negative),
        positives_kept=len(positive) - len(dropped), negatives_rejected=len(negative) - len(passed),
        separable=min(positive) > max(negative),
        dropped_positives=dropped, passed_negatives=passed,
    )
