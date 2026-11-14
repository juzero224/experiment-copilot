"""Whether the effect differs between segments (docs/IMPLEMENTATION_PLAN.md §6.10, D-69).

Each segment's difference comes from the comparison the analysis already made; this
module only weighs them against each other with Cochran's Q. With two segments Q is the
square of the z statistic for the difference of the two differences. Pure: no I/O, spec
access or LLM.
"""

from scipy.stats import chi2

from experiment_copilot.analysis_models import GroupStats, MetricResult


def unit_variance(group: GroupStats, kind: str) -> float:
    """The variance of one unit's value: p(1 − p) for a 0/1 metric, else the SD squared
    (for a ratio, of the linearized values), the same as the comparison's SE (§6.5)."""
    if kind == "binary":
        return group.rate * (1 - group.rate)
    if group.sd is None:
        raise ValueError(f"group {group.variant} has no standard deviation")
    return group.sd**2


def heterogeneity(results: list[MetricResult]) -> tuple[float, int, float, int] | None:
    """Cochran's Q over the segments that could be tested: (Q, df, p-value, segments).

        w_s = 1 / SE_s²,  d̄ = Σ w_s d_s / Σ w_s,  Q = Σ w_s (d_s − d̄)²,  df = S − 1

    None when fewer than two segments could be tested. Assumes independent segments and
    the normal approximation of each difference.
    """
    rows = []
    for m in results:
        if m.outcome == "not_testable":
            continue
        se2 = (
            unit_variance(m.control, m.type) / m.control.users
            + unit_variance(m.treatment, m.type) / m.treatment.users
        )
        if se2 > 0:
            rows.append((m.abs_diff, 1 / se2))
    if len(rows) < 2:
        return None
    total = sum(w for _, w in rows)
    mean = sum(d * w for d, w in rows) / total
    q = sum(w * (d - mean) ** 2 for d, w in rows)
    df = len(rows) - 1
    return q, df, float(chi2.sf(q, df)), len(rows)
