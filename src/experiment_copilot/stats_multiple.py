"""Multiple comparisons in an A/B/n test (docs/IMPLEMENTATION_PLAN.md §6.5.5, D-68).

Each treatment is compared with the control alone. The primary metric is tested at the
Bonferroni level α/k, with intervals at the same level, so the chance of a false positive
for any of the k treatments stays at or below α whatever the comparisons' correlation.
Pure: no I/O, spec access or LLM, and no other project module.
"""


def bonferroni_alpha(alpha: float, comparisons: int) -> float:
    """The significance level for each of `comparisons` tests: α / comparisons.

    P(any of them is a false positive) ≤ Σ α / comparisons = α (Bonferroni inequality).
    """
    if not 0 < alpha < 1:
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    if comparisons < 1:
        raise ValueError(f"comparisons must be at least 1, got {comparisons}")
    return alpha / comparisons
