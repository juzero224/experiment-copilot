"""Defaults, thresholds and environment settings.

Values must match the constants table in docs/IMPLEMENTATION_PLAN.md §6.8.
tests/test_config.py checks that they do.
"""

import os

DEFAULT_ALPHA = 0.05
DEFAULT_POWER = 0.80
DEFAULT_TREATMENT_SHARE = 0.5
DEFAULT_TRAFFIC_FRACTION = 1.0

# Allowed ranges: alpha in (0, 0.2], power in [0.5, 0.99].
ALPHA_RANGE = (0.0, 0.2)
POWER_RANGE = (0.5, 0.99)

MIN_DURATION_DAYS = 7
DURATION_ROUNDING_DAYS = 7
MAX_RECOMMENDED_DAYS = 56

MDE_GRID_RELATIVE = (0.02, 0.05, 0.10, 0.15, 0.20, 0.30)

# New eligible units stated per week or month become a daily average (D-43).
DAYS_PER_WEEK = 7
DAYS_PER_MONTH = 30

# Feasibility table (D-44): baselines when the rate is unknown, and horizons in days
# (2, 4 and 8 weeks, 3, 6 and 12 months). The table starts at the shortest horizon
# that gives each group at least FEASIBILITY_MIN_UNITS_PER_GROUP units.
BASELINE_GRID = (0.05, 0.10, 0.20, 0.30, 0.50, 0.70)
HORIZON_GRID_DAYS = (14, 28, 56, 91, 182, 364)
FEASIBILITY_MIN_UNITS_PER_GROUP = 100

SRM_P_THRESHOLD = 0.001
MIN_CELL_COUNT = 10
# Means and ratios (§6.5.3, D-56): each group needs at least this many units, and at least
# SKEW_SAMPLE_FACTOR × skewness² (Cochran 1977) for the sample mean to be near normal.
MIN_UNITS_FOR_MEAN = 30
SKEW_SAMPLE_FACTOR = 25
EXAMPLE_VALUES_SHOWN = 5
GUARDRAIL_WARN_COUNT = 3
MAX_TREATMENTS = 4  # treatments an A/B/n design may have beside its control (D001, D-68)
SEGMENT_MAX_VALUES = 10  # a segment column with more values is not analyzed (D-69)
SEGMENT_MAX_POSTHOC = 10  # extra columns read and looked at after the results (D-69)
PERIOD_MAX_EMPTY_DAYS = 10  # days without a new unit the report lists by date (D-72)

AGENT_MAX_TURNS = 30
AGENT_MAX_TOOL_CALLS_PER_TURN = 8
AGENT_MAX_CONSECUTIVE_TOOL_ERRORS = 3
CHOICES_MAX_QUESTIONS = 2  # questions one offer_choices call may ask (D-81)
CHOICES_MIN_OPTIONS = 2
CHOICES_MAX_OPTIONS = 4
WINDOW_GRID_DAYS = (7, 14, 30, 60, 90)  # measurement windows an option may hold (D-81)
LLM_OUTPUT_MAX_RETRIES = 1

# Chat Completions supports tool calling for this model only without reasoning (D-34).
DEFAULT_MODEL = "gpt-6-luna"
LLM_REASONING_EFFORT = "none"
LLM_TIMEOUT_SECONDS = 60
LLM_MAX_BLANKS = 200  # an answer that goes on in blanks only is cut and asked again (D-83)
LLM_MAX_OUTPUT_TOKENS = 4000
# Signing in with a ChatGPT plan (D-79): how long to wait for the browser, and how long
# before its end an access token is renewed.
LOGIN_WAIT_SECONDS = 300
TOKEN_REFRESH_SECONDS = 300

# Output with no experiment (help, sample-size) follows EXPCOPILOT_LANG (D-41).
DEFAULT_LANGUAGE = "en"

# conversation.md keeps the confirmation screen at this width, whatever the terminal (D-37).
TRANSCRIPT_WIDTH = 100
# A continued design sends the model at most this many characters of the earlier
# conversation, whole messages, the most recent first (D-70).
RESUME_MAX_CHARS = 20000

# The local screen (D-51): its default port, and how long it waits for new events.
UI_PORT = 8765
UI_POLL_SECONDS = 25
# A results CSV sent to the screen is written to disk this many bytes at a time (D-54).
UPLOAD_CHUNK_BYTES = 1048576
# `expcopilot fetch` takes this many rows at a time from the database (D-61).
FETCH_CHUNK_ROWS = 10000
# Looking more than once (D-64): looks closer than this share of the last one are one
# look, and the integration grid is this share of the smallest step's SD.
PEEKING_MERGE_FRACTION = 0.001
PEEKING_GRID_STEP = 0.1
# Looking at the data in report.html (D-66, §6.9): the optional time column of a results
# CSV, the target number of histogram bins, the quantile above which values share one bin,
# the quantiles shown, and the longest span of days drawn.
TIME_COLUMN = "assigned_at"
DIST_BINS = 20
DIST_TAIL_QUANTILE = 0.99
DIST_QUANTILES = (0.1, 0.25, 0.5, 0.75, 0.9, 0.99)
TREND_MAX_DAYS = 366


def model_name(override: str | None = None) -> str:
    """The model to use: an explicit choice, then EXPCOPILOT_MODEL, then DEFAULT_MODEL."""
    return override or os.environ.get("EXPCOPILOT_MODEL") or DEFAULT_MODEL


def env_language() -> str:
    """Language of output with no experiment: EXPCOPILOT_LANG ("ko..." is Korean), else
    DEFAULT_LANGUAGE (D-41). Output about an experiment follows its request instead."""
    value = os.environ.get("EXPCOPILOT_LANG", "").strip().lower()
    if not value:
        return DEFAULT_LANGUAGE
    return "ko" if value.startswith("ko") else "en"
