"""The design agent tools that compute a table (docs/IMPLEMENTATION_PLAN.md §5.2, §6.4):
mde_tradeoff and feasibility. Split from tools.py when it passed 400 lines (§2.3).

They take no arguments, so the LLM cannot pass numbers into the calculation, and they
leave the spec unchanged. The user is shown the table as the code computed it (D-45);
the LLM gets the same rows to point at.
"""

from experiment_copilot import config, design, stats, stats_means
from experiment_copilot.agent import tables
from experiment_copilot.agent.tool_types import NoArgs, ToolOutcome, error_result
from experiment_copilot.models import ExperimentSpec

NEEDS_MEAN = (
    "A continuous or ratio primary needs baseline_mean and baseline_sd. Record them if the "
    "user states them; otherwise ask the user to compute them from past data with "
    "`expcopilot baseline PAST.csv --spec <spec.json>` (the code reads the file; you never "
    "see it)."
)


def mde_tradeoff(spec: ExperimentSpec, _args: NoArgs, _messages) -> ToolOutcome:
    inputs, primary = spec.inputs, design.primary_metric(spec)
    if primary is None:
        return ToolOutcome(spec, error_result("Define exactly one primary metric first."))
    numeric = primary.type in ("continuous", "ratio")  # D-56
    if numeric and (inputs.baseline_mean is None or inputs.baseline_sd is None):
        return ToolOutcome(spec, error_result(NEEDS_MEAN))
    if not numeric and inputs.baseline_rate is None:
        return ToolOutcome(spec, error_result("Record baseline_rate first."))
    try:
        settings = (
            primary.desired_direction,
            design.primary_alpha(spec),  # α / k with several treatments (D-68)
            inputs.power.value,
            inputs.treatment_share.value,
            inputs.daily_eligible(),
            inputs.traffic_fraction.value,
        )
        if numeric:
            options = stats_means.mean_mde_tradeoff(
                inputs.baseline_mean.value,
                inputs.baseline_sd.value,
                *settings,
                groups=_groups(spec),
            )
        else:
            options = stats.mde_tradeoff(
                inputs.baseline_rate.value, *settings, groups=_groups(spec)
            )
    except ValueError as error:
        return ToolOutcome(spec, error_result(f"Cannot compute the table: {error}"))
    target = "target_value" if numeric else "target_rate"
    rows = [
        {
            "relative_mde": o.relative_mde,
            target: o.sample_size.p_treatment,
            "n_control": o.sample_size.n_control,
            "n_treatment": o.sample_size.n_treatment,
            "required_days": o.duration.required_days if o.duration else None,
            "recommended_days": o.duration.recommended_days if o.duration else None,
            "exceeds_max_days": o.exceeds_max_days,
        }
        for o in options
    ]
    return ToolOutcome(
        spec,
        {
            "ok": True,
            "direction": primary.desired_direction,
            "rows": rows,
            "note": "Fixed candidates, already shown to the user as a table. Do not restate "
            "or add up its numbers; ask from what improvement on the change would be worth "
            "it. Offer three or four rows spread over the whole table, not its first ones; "
            "when some rows have exceeds_max_days false, offer mostly those. "
            "Each answer you offer says its relative MDE in plain words ('worth it from a "
            "relative 10% increase'), and your message says that the target rate or value in "
            "that row of the table is where the metric would end up. If the user's reply "
            "describes a different change than the row they name, say so and ask again before "
            "recording it.",
        },
        shown=tables.tradeoff_table(spec, options),
    )


def feasibility(spec: ExperimentSpec, _args: NoArgs, _messages) -> ToolOutcome:
    inputs, primary = spec.inputs, design.primary_metric(spec)
    if primary is None:
        return ToolOutcome(spec, error_result("Define exactly one primary metric first."))
    daily = inputs.daily_eligible()
    if daily is None:
        return ToolOutcome(
            spec,
            error_result("Record the number of new eligible units (per day, week or month) first."),
        )
    numeric = primary.type in ("continuous", "ratio")  # D-56: no grid, the SD is needed
    if numeric and (inputs.baseline_mean is None or inputs.baseline_sd is None):
        return ToolOutcome(spec, error_result(NEEDS_MEAN))
    known = numeric or inputs.baseline_rate is not None
    groups = _groups(spec)
    try:
        settings = (
            daily,
            inputs.traffic_fraction.value,
            primary.desired_direction,
            design.primary_alpha(spec),  # α / k with several treatments (D-68)
            inputs.power.value,
            inputs.treatment_share.value,
        )
        if numeric:
            skewness = inputs.baseline_skewness.value if inputs.baseline_skewness else None
            result = stats_means.mean_feasibility(
                inputs.baseline_mean.value,
                inputs.baseline_sd.value,
                skewness,
                *settings,
                groups=groups,
            )
        else:
            baselines = [inputs.baseline_rate.value] if known else list(config.BASELINE_GRID)
            result = stats.feasibility(baselines, *settings, groups=groups)
    except ValueError as error:
        return ToolOutcome(spec, error_result(f"Cannot compute the table: {error}"))
    baseline_key = "baseline_mean" if numeric else "baseline_rate"
    smallest_key = "smallest_detectable_value" if numeric else "smallest_detectable_rate"
    return ToolOutcome(
        spec,
        {
            "ok": True,
            "direction": primary.desired_direction,
            "baseline_known": known,
            "periods": [
                {
                    "days": h.days,
                    "name": tables.period_name(h.days, "en"),
                    "n_control": h.n_control,
                    "n_treatment": h.n_treatment,
                    "n_total": h.n_control + (groups - 1) * h.n_treatment,
                }
                for h in result.horizons
            ],
            "rows": [
                {
                    baseline_key: row.p_control,
                    "by_period": [
                        {"days": h.days, smallest_key: rate, "rough": rough}
                        for h, rate, rough in zip(
                            result.horizons, row.p_treatment, row.rough, strict=True
                        )
                    ],
                }
                for row in result.rows
            ],
            "note": "The user already sees this table: for each baseline and period, the "
            "closest rate the experiment could tell apart (null: nothing detectable). Do not "
            "restate or add up its numbers; point to a row and column and explain what it "
            "means for the decision and the options.",
        },
        shown=tables.feasibility_table(spec, result),
    )


def _groups(spec: ExperimentSpec) -> int:
    """The control and every treatment: 2, or more in an A/B/n design (D-68)."""
    return max(2, len(spec.treatment_keys()) + 1)
