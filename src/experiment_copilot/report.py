"""Report rendering (docs/IMPLEMENTATION_PLAN.md §10).

Number formats are defined here and nowhere else (§10.3).
"""


def rate(value: float) -> str:
    """0.1 -> '10.00%'"""
    return f"{value:.2%}"


def points(value: float) -> str:
    """0.01 -> '+1.00 pp' (percentage points)"""
    return f"{value * 100:+.2f} pp"


def relative(value: float) -> str:
    """0.1 -> '+10.0%'"""
    return f"{value:+.1%}"


def count(value: int) -> str:
    """14749 -> '14,749'"""
    return f"{value:,}"
