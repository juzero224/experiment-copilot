"""Results CSV loading, data quality checks and group counts (docs/IMPLEMENTATION_PLAN.md §8).

Every value is read as text and converted explicitly; pandas never guesses types. A
quality problem is reported, never guessed at or silently dropped (CLAUDE.md rule 15).
The wording of each check lives in checks.DATA_CHECKS; this module only finds problems
and describes them in the request's language (D-41).

Two formats (§8.1): one row per unit, or one row per variant with totals (aggregated,
D-53). Totals cannot show missing values, duplicates or cross-assignment, so those checks
are not run on them and question U05 asks instead.
"""

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pandas as pd

from experiment_copilot import config, storage, text
from experiment_copilot.models import ExperimentSpec, InputInfo

TRUE_VALUES = frozenset({"1", "true"})
BINARY_VALUES = TRUE_VALUES | {"0", "false"}
QUALITY_CODES = ("Q01", "Q02", "Q03", "Q04", "Q05", "Q06", "Q07")
DataFormat = Literal["auto", "user", "aggregated"]
USERS_COLUMN = "users"  # an aggregated CSV's units per variant, whatever the unit (D-38)
NOT_CHECKABLE_FROM_TOTALS = ("Q02", "Q05", "Q06")  # U05 asks instead (D-53)


class DataError(Exception):
    """The results file could not be read. The message says what to do."""


@dataclass(frozen=True)
class LoadedCsv:
    frame: pd.DataFrame  # every cell is text with surrounding spaces removed
    info: InputInfo
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class Quality:
    """Result of check_quality. A code not in failures or skipped passed."""

    user_col: str
    variant_col: str
    failures: dict[str, str]  # code -> what is wrong
    skipped: tuple[str, ...]  # codes that could not run because an earlier check failed
    cross_assigned_examples: tuple[str, ...]  # Q06 user ids, for the terminal only
    not_checkable: tuple[str, ...] = ()  # codes totals cannot show (aggregated CSV, D-53)

    @property
    def passed(self) -> bool:
        return not self.failures


def load_csv(
    path: Path,
    encoding: str | None = None,
    user_col: str = "user_id",
    lang: str = "en",
    data_format: DataFormat = "auto",
) -> LoadedCsv:
    """Read a results CSV (§8.1, §8.2). Raises OSError or DataError."""
    return parse_csv(path.read_bytes(), path, encoding, user_col, lang, data_format)


def parse_csv(
    raw: bytes,
    path: Path,
    encoding: str | None = None,
    user_col: str = "user_id",
    lang: str = "en",
    data_format: DataFormat = "auto",
) -> LoadedCsv:
    """load_csv for bytes already in hand (the local screen's upload, D-52); `path` is
    where the file is or will be saved, for messages and the input record.

    "auto" reads an aggregated CSV when there is a users column and no id column (D-53).
    """
    t = text.translator(lang)
    content, used, warnings = _decode(raw, encoding, t)
    try:
        frame = pd.read_csv(io.StringIO(content), dtype=str, keep_default_na=False, na_filter=False)
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as error:
        raise DataError(
            t("Could not read {path} as CSV: {error}", path=path, error=error)
        ) from error
    frame.columns = [str(column).strip() for column in frame.columns]
    frame = frame.apply(lambda column: column.str.strip())
    aggregated = data_format == "aggregated" or (
        data_format == "auto" and USERS_COLUMN in frame.columns and user_col not in frame.columns
    )
    info = InputInfo(
        path=str(path),
        sha256=storage.sha256(raw),
        format="aggregated" if aggregated else "user",
        encoding=used,
        rows=len(frame),
    )
    return LoadedCsv(frame=frame, info=info, warnings=warnings)


def metric_columns(spec: ExperimentSpec) -> dict[str, str]:
    """Metric name -> CSV column, for the metrics v0.1 analyzes (binary)."""
    return {m.name: m.column or m.name for m in spec.metrics if m.type == "binary"}


def check_quality(
    data: LoadedCsv, spec: ExperimentSpec, user_col: str = "user_id", variant_col: str = "variant"
) -> Quality:
    """Data quality checks Q01–Q07 (§8.3). Each one passes or fails; none is a warning."""
    t = text.translator(text.language(spec.request))
    if data.info.format == "aggregated":
        return _check_totals(data.frame, spec, user_col, variant_col, t)
    frame = data.frame
    columns = [user_col, variant_col, *dict.fromkeys(metric_columns(spec).values())]
    absent = [column for column in columns if column not in frame.columns]
    if absent:
        return Quality(
            user_col,
            variant_col,
            {"Q01": t("Missing columns: {columns}.", columns=", ".join(absent))},
            QUALITY_CODES[1:],
            (),
        )

    failures: dict[str, str] = {}
    blanks = {column: int((frame[column] == "").sum()) for column in columns}
    if any(blanks.values()):
        counts = ", ".join(f"{column} {n}" for column, n in blanks.items() if n)
        failures["Q02"] = t(
            "Empty values: {counts}. They are not treated as 0; fix the source data.",
            counts=counts,
        )

    keys = [variant.key for variant in spec.variants]
    unknown = sorted(set(frame[variant_col]) - set(keys) - {""})
    if unknown:
        failures["Q03"] = t(
            "Values not in this design: {values}. Expected one of: {keys}.",
            values=_examples(unknown, t),
            keys=", ".join(keys),
        )

    bad = []
    for column in columns[2:]:
        values = frame[column].str.lower()
        invalid = sorted(set(values[(values != "") & ~values.isin(BINARY_VALUES)]))
        if invalid:
            bad.append(f"{column}: {_examples(invalid, t)}")
    if bad:
        failures["Q04"] = t("Values that are not 0/1 or true/false: {bad}.", bad="; ".join(bad))

    known = frame[(frame[user_col] != "") & frame[variant_col].isin(keys)]
    repeated = known[known.duplicated([variant_col, user_col], keep=False)][user_col].nunique()
    if repeated:
        failures["Q05"] = t(
            "{ids} more than once in the same group. This looks like event-level data; "
            "aggregate it to one row per user first.",
            ids=_ids(repeated),
            n=repeated,
        )

    groups = [set(known.loc[known[variant_col] == key, user_col]) for key in keys]
    both = sorted(set.intersection(*groups)) if groups else []
    if both:
        failures["Q06"] = t(
            "{ids} in both groups. They are not removed automatically. Possible causes: the "
            "assignment logic, user id mapping, or how logs were joined. Fix the source data, "
            "then analyze again.",
            ids=_ids(len(both)),
            n=len(both),
        )

    empty = [key for key, users in zip(keys, groups, strict=True) if not users]
    if empty:
        failures["Q07"] = t("No rows in group {groups}.", groups=", ".join(empty))

    return Quality(user_col, variant_col, failures, (), tuple(both[: config.EXAMPLE_VALUES_SHOWN]))


def group_counts(
    data: LoadedCsv, spec: ExperimentSpec, quality: Quality
) -> tuple[dict[str, int], dict[str, dict[str, int]]]:
    """Users per variant, and conversions per metric and variant. Only after checks pass."""
    if not quality.passed:
        raise ValueError("group counts need data that passed the quality checks")
    frame = data.frame
    if data.info.format == "aggregated":  # one row per variant, checked by _check_totals
        rows = frame.set_index(quality.variant_col)
        users = {v.key: int(rows.at[v.key, USERS_COLUMN]) for v in spec.variants}
        conversions = {
            name: {v.key: int(rows.at[v.key, column]) for v in spec.variants}
            for name, column in metric_columns(spec).items()
        }
        return users, conversions
    by_variant = frame.groupby(quality.variant_col)
    users = {v.key: int(by_variant.size().get(v.key, 0)) for v in spec.variants}
    conversions = {}
    for name, column in metric_columns(spec).items():
        converted = frame[column].str.lower().isin(TRUE_VALUES)
        totals = converted.groupby(frame[quality.variant_col]).sum()
        conversions[name] = {v.key: int(totals.get(v.key, 0)) for v in spec.variants}
    return users, conversions


def _check_totals(
    frame: pd.DataFrame, spec: ExperimentSpec, user_col: str, variant_col: str, t
) -> Quality:
    """The checks an aggregated CSV allows (§8.3, D-53): Q01 columns, Q03 one row per
    design variant, Q04 whole counts no larger than the group's users, Q07 no empty group.
    Rows of the same group are never added up (CLAUDE.md rule 15)."""
    counts = [USERS_COLUMN, *dict.fromkeys(metric_columns(spec).values())]
    absent = [column for column in (variant_col, *counts) if column not in frame.columns]
    if absent:
        failures = {"Q01": t("Missing columns: {columns}.", columns=", ".join(absent))}
        skipped = tuple(c for c in QUALITY_CODES[1:] if c not in NOT_CHECKABLE_FROM_TOTALS)
        return Quality(user_col, variant_col, failures, skipped, (), NOT_CHECKABLE_FROM_TOTALS)

    failures: dict[str, str] = {}
    keys = [variant.key for variant in spec.variants]
    variants = frame[variant_col]
    groups = []
    unknown = sorted(set(variants) - set(keys))
    if unknown:
        groups.append(
            t(
                "Values not in this design: {values}. Expected one of: {keys}.",
                values=_examples(unknown, t),
                keys=", ".join(keys),
            )
        )
    repeated = [key for key in keys if (variants == key).sum() > 1]
    if repeated:
        groups.append(
            t(
                "More than one row for group {groups}; rows are not added up.",
                groups=", ".join(repeated),
            )
        )
    if groups:
        failures["Q03"] = " ".join(groups)

    whole = {column: frame[column].str.fullmatch(r"\d+") for column in counts}
    users = frame[USERS_COLUMN].where(whole[USERS_COLUMN], "-1").astype("int64")  # -1: not whole
    bad = []
    for column in counts:
        invalid = sorted(set(frame.loc[~whole[column], column]))
        if invalid:
            bad.append(f"{column}: {_examples(invalid, t)}")
    over = []
    for column in counts[1:]:
        valid = whole[USERS_COLUMN] & whole[column]
        above = valid & (frame[column].where(valid, "0").astype("int64") > users)
        if above.any():
            over.append(f"{column}: {', '.join(sorted(set(variants[above])))}")
    problems = []
    if bad:
        problems.append(
            t("Values that are not whole numbers of 0 or more: {bad}.", bad="; ".join(bad))
        )
    if over:
        problems.append(t("More converted than users in the group: {over}.", over="; ".join(over)))
    if problems:
        failures["Q04"] = " ".join(problems)

    empty = [key for key in keys if not ((variants == key) & (users != 0)).any()]
    if empty:
        failures["Q07"] = t("No row, or 0 users, for group {groups}.", groups=", ".join(empty))

    return Quality(user_col, variant_col, failures, (), (), NOT_CHECKABLE_FROM_TOTALS)


def _decode(raw: bytes, encoding: str | None, t) -> tuple[str, str, tuple[str, ...]]:
    if encoding is not None:
        try:
            return raw.decode(encoding), encoding, ()
        except (UnicodeDecodeError, LookupError) as error:
            raise DataError(
                t("Could not read the file as {encoding}: {error}", encoding=encoding, error=error)
            ) from error
    try:
        return raw.decode("utf-8-sig"), "utf-8-sig", ()
    except UnicodeDecodeError:
        pass
    try:
        content = raw.decode("cp949")
    except UnicodeDecodeError as error:
        raise DataError(
            t("Could not read the file as UTF-8 or CP949. Pass its encoding with --encoding.")
        ) from error
    warning = t(
        "The file is not UTF-8, so it was read as CP949 (Korean Windows). Check that text "
        "looks right, or pass --encoding."
    )
    return content, "cp949", (warning,)


def _ids(n: int) -> str:
    """English subject for Q05 and Q06; the Korean sentences use the count instead."""
    return "1 id appears" if n == 1 else f"{n} ids appear"


def _examples(values: list[str], t) -> str:
    shown = ", ".join(f"'{value}'" for value in values[: config.EXAMPLE_VALUES_SHOWN])
    more = len(values) - config.EXAMPLE_VALUES_SHOWN
    return t("{shown} and {more} more", shown=shown, more=more) if more > 0 else shown
