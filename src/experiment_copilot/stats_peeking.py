"""The false positive rate of looking at a fixed-sample experiment more than once
(docs/IMPLEMENTATION_PLAN.md §6.7.6, D-64).

Each look tests the same metric at the same two-sided alpha on the data so far. If the
change has no effect and the experiment stops at the first look that is significant, the
chance of a false "significant" grows with every look. With t_k the share of the planned
sample at look k, the test statistics are Z_k = B(t_k) / √t_k for a Brownian motion B, and

    P(false positive) = 1 − P(|B(t_k)| < c·√t_k at every look),  c = z_{1−α/2}

computed by the recursive numerical integration of Armitage, McPherson and Rowe (1969):
deterministic, with Simpson's rule on a grid finer than the smallest step between looks.

Pure functions like stats.py (§2.3).
"""

import math
from collections.abc import Sequence
from statistics import NormalDist

import numpy as np

from experiment_copilot import config


def looks(fractions: Sequence[float]) -> list[float]:
    """The looks as distinct information fractions, in order. Looks closer than
    PEEKING_MERGE_FRACTION of the last one are the same look; non-positive ones are left
    out (no data seen)."""
    ordered = sorted(f for f in fractions if f > 0)
    if not ordered:
        return []
    gap = config.PEEKING_MERGE_FRACTION * ordered[-1]
    kept = [ordered[0]]
    for fraction in ordered[1:]:
        if fraction - kept[-1] >= gap:
            kept.append(fraction)
        else:
            kept[-1] = fraction  # the same look; keep the later amount of data
    return kept


def repeated_false_positive(fractions: Sequence[float], alpha: float) -> float:
    """P(at least one look is significant at two-sided alpha | no effect), stopping at the
    first one, for looks at these information fractions (any scale: only their ratios
    matter). One look gives alpha."""
    if not 0 < alpha < 1:
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    times = looks(fractions)
    if not times:
        raise ValueError("at least one look with data is needed")
    last = times[-1]
    times = [time / last for time in times]  # the planned scale does not matter
    c = NormalDist().inv_cdf(1 - alpha / 2)
    steps = [times[0], *(b - a for a, b in zip(times, times[1:], strict=False))]
    step = config.PEEKING_GRID_STEP * math.sqrt(min(steps))

    grid, weights = _grid(c * math.sqrt(times[0]), step)
    density = _normal(grid, math.sqrt(times[0]))
    for k in range(1, len(times)):
        nxt, nxt_weights = _grid(c * math.sqrt(times[k]), step)
        sd = math.sqrt(steps[k])
        kernel = _normal(nxt[:, None] - grid[None, :], sd)
        density = kernel @ (weights * density)
        grid, weights = nxt, nxt_weights
    kept = float(np.sum(weights * density))
    return min(1.0, max(0.0, 1.0 - kept))


def _grid(bound: float, step: float) -> tuple[np.ndarray, np.ndarray]:
    """An odd number of evenly spaced points on [−bound, bound] and their Simpson weights."""
    intervals = max(2, math.ceil(2 * bound / step))
    intervals += intervals % 2
    points = np.linspace(-bound, bound, intervals + 1)
    h = 2 * bound / intervals
    weights = np.ones(intervals + 1)
    weights[1:-1:2] = 4
    weights[2:-1:2] = 2
    return points, weights * h / 3


def _normal(x: np.ndarray, sd: float) -> np.ndarray:
    return np.exp(-0.5 * (x / sd) ** 2) / (sd * math.sqrt(2 * math.pi))
