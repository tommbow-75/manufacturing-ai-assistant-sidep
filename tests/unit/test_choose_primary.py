"""Spec for picking the primary model from the CV comparison (D13, ADR-006, ADR-007).

Rule: among the class-weighted candidates (ADR-007; the unweighted runs are the control),
the highest mean CV PR-AUC. Ties: lower standard deviation, then the simpler model
(logistic regression, then random forest, then gradient boosting).
"""

from ml.select import choose_primary


def result(mean, std=0.01):
    return {"mean": {"pr_auc": mean}, "std": {"pr_auc": std}}


def comparison(**by_model):
    """by_model: model_type=(balanced mean, unweighted mean) or ((mean, std), (mean, std))."""
    out = {}
    for model_type, (balanced, unweighted) in by_model.items():
        out[model_type] = {
            "class_weight_balanced": result(*balanced) if isinstance(balanced, tuple) else result(balanced),
            "no_weighting": result(*unweighted) if isinstance(unweighted, tuple) else result(unweighted),
        }
    return out


def test_highest_mean_pr_auc_among_the_class_weighted_candidates():
    results = comparison(
        logistic_regression=(0.46, 0.50),
        random_forest=(0.89, 0.90),          # best overall is unweighted: a control, not a candidate
        hist_gradient_boosting=(0.893, 0.887),
    )

    assert choose_primary(results) == ("hist_gradient_boosting", "class_weight_balanced")


def test_all_candidates_when_the_weighting_is_not_fixed():
    results = comparison(
        logistic_regression=(0.46, 0.50),
        random_forest=(0.89, 0.90),
        hist_gradient_boosting=(0.893, 0.887),
    )

    assert choose_primary(results, weighting=None) == ("random_forest", "no_weighting")


def test_tie_on_mean_goes_to_the_lower_standard_deviation():
    results = comparison(
        logistic_regression=((0.5, 0.05), 0.1),
        random_forest=((0.9, 0.03), 0.1),
        hist_gradient_boosting=((0.9, 0.02), 0.1),
    )

    assert choose_primary(results) == ("hist_gradient_boosting", "class_weight_balanced")


def test_full_tie_goes_to_the_simpler_model():
    results = comparison(
        hist_gradient_boosting=(1.0, 1.0),
        random_forest=(1.0, 1.0),
        logistic_regression=(1.0, 1.0),
    )

    assert choose_primary(results) == ("logistic_regression", "class_weight_balanced")
