"""Results CSV loading, data quality checks and group counts (docs/IMPLEMENTATION_PLAN.md §8).

Every value is read as text and converted explicitly; pandas never guesses types. A
quality problem is reported, never guessed at or silently dropped (CLAUDE.md rule 15).
The wording of each check lives in checks.DATA_CHECKS; this module only finds problems
and describes them in the request's language (D-41).

Two formats (§8.1): one row per unit, or one row per variant with totals (aggregated,
D-53, checked in data_totals.py). Totals cannot show missing values, duplicates or
cross-assignment, so those checks are not run on them and question U05 asks instead.
Metrics are 0/1, one number per unit, or a numerator and a denominator per unit (D-56).
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd

from experiment_copilot import config, stats, stats_means, storage, text
from experiment_copilot.analysis_models import GroupStats, InputInfo, QueryRecord
from experiment_copilot.models import ExperimentSpec

TRUE_VALUES = frozenset({"1", "true"})
BINARY_VALUES = TRUE_VALUES | {"0", "false"}
QUALITY_CODES = ("Q01", "Q02", "Q03", "Q04", "Q05", "Q06", "Q07")
DataFormat = Literal["auto", "user", "aggregated"]
USERS_COLUMN = "users"  # an aggregated CSV's units per variant, whatever the unit (D-38)
NOT_CHECKABLE_FROM_TOTALS = ("Q02", "Q05", "Q06")  # U05 asks instead (D-53)
TOTALS_SUFFIXES = ("_mean", "_sd", "_skew")  # an aggregated continuous metric (D-58)


class DataError(Exception):
    """The results file could not be read. The message says what to do."""


@dataclass(frozen=True)
class LoadedCsv:
    frame: pd.DataFrame  # every cell is text with surrounding spaces removed
    info: InputInfo
    warnings: tuple[str, ...]
    header: tuple[str, ...] = ()  # every column of the file, read or not (D-69)


@dataclass(frozen=True)
class Quality:
    """Result of check_quality. A code not in failures or skipped passed."""

    user_col: str
    variant_col: str
    failures: dict[str, str]  # code -> what is wrong
    skipped: tuple[str, ...]  # codes that could not run because an earlier check failed
    cross_assigned_examples: tuple[str, ...]  # Q06 user ids, for the terminal only
    not_checkable: tuple[str, ...] = ()  # codes totals cannot show (aggregated CSV, D-53)
    skew_unknown: tuple[str, ...] = ()  # continuous metrics whose totals had no skewness (D-58)

    @property
    def passed(self) -> bool:
        return not self.failures

    @property
    def from_totals(self) -> bool:
        """The data was an aggregated CSV, so some checks could not run (D-53)."""
        return bool(self.not_checkable)


def load_csv(
    path: Path,
    encoding: str | None = None,
    user_col: str = "user_id",
    lang: str = "en",
    data_format: DataFormat = "auto",
    columns: set[str] | None = None,
    shown_path: Path | None = None,
    extra_columns: int = 0,
) -> LoadedCsv:
    """Read a results CSV (§8.1, §8.2). Raises OSError or DataError.

    pandas reads the file in the given encoding (else UTF-8, then CP949 with a warning),
    so neither its bytes nor a decoded copy is held whole, and the SHA-256 is computed
    while reading the file in pieces (D-60). With `columns`, only those columns are kept;
    the format is still decided from the whole header. "auto" reads an aggregated CSV
    when there is a users column and no id column (D-53). `shown_path` is the path to
    record and show when the file is a temporary copy (the local screen, D-54).
    `extra_columns` keeps that many more columns, in header order, for segments looked
    at after the results (D-69).
    """
    t = text.translator(lang)
    shown = shown_path or path
    sha256 = storage.file_sha256(path)
    attempts = [encoding] if encoding is not None else ["utf-8-sig", "cp949"]
    for used in attempts:
        try:
            names = list(pd.read_csv(path, encoding=used, nrows=0, dtype=str).columns)
            frame = pd.read_csv(
                path,
                encoding=used,
                dtype=str,
                keep_default_na=False,
                na_filter=False,
                usecols=_kept(names, columns, extra_columns),
            )
            break
        except UnicodeDecodeError as error:
            if encoding is not None:
                raise DataError(
                    t("Could not read the file as {encoding}: {error}", encoding=used, error=error)
                ) from error
            if used == attempts[-1]:
                raise DataError(
                    t(
                        "Could not read the file as UTF-8 or CP949. Pass its encoding with "
                        "--encoding."
                    )
                ) from error
        except LookupError as error:
            raise DataError(
                t("Could not read the file as {encoding}: {error}", encoding=used, error=error)
            ) from error
        except (pd.errors.ParserError, pd.errors.EmptyDataError) as error:
            raise DataError(
                t("Could not read {path} as CSV: {error}", path=shown, error=error)
            ) from error
    warnings = ()
    if encoding is None and used == "cp949":
        warnings = (
            t(
                "The file is not UTF-8, so it was read as CP949 (Korean Windows). Check that "
                "text looks right, or pass --encoding."
            ),
        )
    frame.columns = [str(column).strip() for column in frame.columns]
    for column in frame.columns:  # one column at a time keeps the peak low
        frame[column] = frame[column].str.strip()
    header = {str(name).strip() for name in names}
    aggregated = data_format == "aggregated" or (
        data_format == "auto" and USERS_COLUMN in header and user_col not in header
    )
    record = shown.with_suffix(".fetch.json")  # written by `expcopilot fetch` (D-61)
    info = InputInfo(
        path=str(shown),
        sha256=sha256,
        format="aggregated" if aggregated else "user",
        encoding=used,
        rows=len(frame),
        query=QueryRecord.model_validate_json(record.read_text(encoding="utf-8"))
        if record.is_file()
        else None,
    )
    return LoadedCsv(
        frame=frame,
        info=info,
        warnings=warnings,
        header=tuple(str(name).strip() for name in names),
    )


def needed_columns(
    spec: ExperimentSpec, user_col: str = "user_id", variant_col: str = "variant"
) -> set[str]:
    """Every column an analysis of this design may read, in either format (D-60): the id,
    the variant, `users`, the time column (D-66), each metric's columns and an aggregated
    continuous metric's `_mean`, `_sd` and `_skew`."""
    columns = {user_col, variant_col, USERS_COLUMN, config.TIME_COLUMN}
    for metric_cols in value_columns(spec).values():
        columns.update(metric_cols)
    for m in spec.metrics:
        if m.type == "continuous":
            columns.update((m.column or m.name) + suffix for suffix in TOTALS_SUFFIXES)
    return columns | {s.column for s in spec.segments}  # registered segments (D-69)


def _kept(names: list[str], columns: set[str] | None, extra: int = 0):
    """usecols for read_csv: the wanted columns as they are written in the header, and up
    to `extra` others in header order, or the first column alone when none is there, so
    the row count is still right."""
    if columns is None:
        return None
    kept = [name for name in names if str(name).strip() in columns]
    kept += [name for name in names if str(name).strip() not in columns][:extra]
    return kept or names[:1]


def metric_columns(spec: ExperimentSpec) -> dict[str, str]:
    """Metric name -> CSV column, for the 0/1 (binary) metrics."""
    return {m.name: m.column or m.name for m in spec.metrics if m.type == "binary"}


def value_columns(spec: ExperimentSpec) -> dict[str, list[str]]:
    """Metric name -> the CSV columns its values come from, for every analyzed metric: one
    column for binary and continuous metrics, numerator and denominator for ratios (D-56)."""
    columns = {}
    for m in spec.metrics:
        if m.type == "unsupported":
            continue
        column = m.column or m.name
        extra = [m.denominator_column] if m.type == "ratio" and m.denominator_column else []
        columns[m.name] = [column, *extra]
    return columns


def check_quality(
    data: LoadedCsv, spec: ExperimentSpec, user_col: str = "user_id", variant_col: str = "variant"
) -> Quality:
    """Data quality checks Q01–Q07 (§8.3). Each one passes or fails; none is a warning."""
    t = text.translator(text.language(spec.request))
    if data.info.format == "aggregated":
        from experiment_copilot import data_totals

        return data_totals.check_totals(data.frame, spec, user_col, variant_col, t)
    frame = data.frame
    metric_cols = list(dict.fromkeys(c for cols in value_columns(spec).values() for c in cols))
    columns = [user_col, variant_col, *metric_cols]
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
    unknown = sorted(set(frame[variant_col].unique()) - set(keys) - {""})
    if unknown:
        failures["Q03"] = t(
            "Values not in this design: {values}. Expected one of: {keys}.",
            values=example_values(unknown, t),
            keys=", ".join(keys),
        )

    problems = _value_problems(frame, spec, variant_col, keys, t)
    if problems:
        failures["Q04"] = " ".join(problems)

    known_rows = (frame[user_col] != "") & frame[variant_col].isin(keys)
    known = frame.loc[known_rows, [variant_col, user_col]]
    # Ids that appear more than once anywhere are the only candidates for Q05 and Q06, so
    # one pass over the id column replaces a set of ids per group (D-60).
    again = known[known[user_col].duplicated(keep=False)]
    repeated = again[again.duplicated([variant_col, user_col], keep=False)][user_col].nunique()
    if repeated:
        failures["Q05"] = t(
            "{ids} more than once in the same group. This looks like event-level data; "
            "aggregate it to one row per user first.",
            ids=_ids(repeated),
            n=repeated,
        )

    # An id in more than one group: with several treatments, two of them are enough (D-68).
    in_groups = again.groupby(user_col)[variant_col].nunique()
    both = sorted(in_groups.index[in_groups > 1]) if keys else []
    if both:
        failures["Q06"] = (
            t(
                "{ids} in more than one group. They are not removed automatically. Possible "
                "causes: the assignment logic, user id mapping, or how logs were joined. Fix "
                "the source data, then analyze again.",
                ids=_ids(len(both)),
                n=len(both),
            )
            if spec.several_treatments()
            else t(
                "{ids} in both groups. They are not removed automatically. Possible causes: "
                "the assignment logic, user id mapping, or how logs were joined. Fix the "
                "source data, then analyze again.",
                ids=_ids(len(both)),
                n=len(both),
            )
        )

    sizes = known[variant_col].value_counts()
    empty = [key for key in keys if not sizes.get(key, 0)]
    if empty:
        failures["Q07"] = t("No rows in group {groups}.", groups=", ".join(empty))

    return Quality(user_col, variant_col, failures, (), tuple(both[: config.EXAMPLE_VALUES_SHOWN]))


def group_counts(
    data: LoadedCsv, spec: ExperimentSpec, quality: Quality
) -> tuple[dict[str, int], dict[str, dict[str, int]]]:
    """Users per variant, and conversions per 0/1 metric and variant. Only after checks pass."""
    if not quality.passed:
        raise ValueError("group counts need data that passed the quality checks")
    frame = data.frame
    if data.info.format == "aggregated":  # one row per variant, checked by data_totals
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
        converted = frame[column].isin(_true_spellings(frame[column]))
        totals = converted.groupby(frame[quality.variant_col]).sum()
        conversions[name] = {v.key: int(totals.get(v.key, 0)) for v in spec.variants}
    return users, conversions


def metric_groups(
    data: LoadedCsv, spec: ExperimentSpec, quality: Quality
) -> tuple[dict[str, int], dict[str, dict[str, GroupStats]]]:
    """Users per variant, and each analyzed metric's numbers per variant (D-56): conversions
    for 0/1 metrics, mean, SD and skewness for continuous ones, the ratio and its linearized
    SD for ratios. Only after the checks pass."""
    users, conversions = group_counts(data, spec, quality)
    if data.info.format == "aggregated":
        from experiment_copilot import data_totals

        return users, data_totals.totals_groups(data.frame, spec, quality, users, conversions)
    frame = data.frame
    variant = frame[quality.variant_col]
    groups: dict[str, dict[str, GroupStats]] = {}
    for m in spec.metrics:
        if m.type == "unsupported":
            continue
        columns = value_columns(spec)[m.name]
        by_variant = {}
        for v in spec.variants:
            rows = variant == v.key
            if m.type == "binary":
                by_variant[v.key] = stats.group_stats(
                    v.key, users[v.key], conversions[m.name][v.key]
                )
            elif m.type == "continuous":
                by_variant[v.key] = stats_means.mean_stats(
                    v.key, numbers(frame.loc[rows, columns[0]])
                )
            else:
                by_variant[v.key] = stats_means.ratio_stats(
                    v.key,
                    numbers(frame.loc[rows, columns[0]]),
                    numbers(frame.loc[rows, columns[1]]),
                )
        groups[m.name] = by_variant
    return users, groups


def _value_problems(
    frame: pd.DataFrame, spec: ExperimentSpec, variant_col: str, keys, t
) -> list[str]:
    """Q04 for one row per unit: 0/1 values for binary metrics, finite numbers for the
    others, ratio denominators not negative and not all 0 in a group (D-56)."""
    binary, numeric, denominators = [], [], []
    for m in spec.metrics:
        if m.type == "unsupported":
            continue
        columns = value_columns(spec)[m.name]
        (binary if m.type == "binary" else numeric).append(columns[0])
        if m.type == "ratio" and len(columns) > 1:
            numeric.append(columns[1])
            denominators.append(columns[1])
    bad, not_numbers = [], []
    for column in dict.fromkeys(binary):
        # A 0/1 column has a few distinct spellings; check those, not every row (D-60).
        invalid = sorted(
            {v.lower() for v in frame[column].unique() if v and v.lower() not in BINARY_VALUES}
        )
        if invalid:
            bad.append(f"{column}: {example_values(invalid, t)}")
    for column in dict.fromkeys(numeric):
        parsed = pd.to_numeric(frame[column], errors="coerce")
        invalid = sorted(set(frame.loc[(frame[column] != "") & ~np.isfinite(parsed), column]))
        if invalid:
            not_numbers.append(f"{column}: {example_values(invalid, t)}")
    problems = []
    if bad:
        problems.append(t("Values that are not 0/1 or true/false: {bad}.", bad="; ".join(bad)))
    if not_numbers:
        problems.append(t("Values that are not numbers: {bad}.", bad="; ".join(not_numbers)))
    zero = []
    for column in dict.fromkeys(denominators):
        parsed = pd.to_numeric(frame[column], errors="coerce")
        if (parsed < 0).any():
            problems.append(t("Negative denominators in {column}.", column=column))
        totals = parsed.groupby(frame[variant_col]).sum()
        zero += [f"{column}: {key}" for key in keys if key in totals and not totals[key] > 0]
    if zero:
        problems.append(
            t("Denominators that add up to 0 in a group: {groups}.", groups="; ".join(zero))
        )
    return problems


def _true_spellings(column: pd.Series) -> list[str]:
    """The values of a checked 0/1 column that mean a conversion: 1 and true in any case."""
    return [value for value in column.unique() if value.lower() in TRUE_VALUES]


def numbers(column: pd.Series) -> np.ndarray:
    """A checked numeric column as floats (Q02 and Q04 passed)."""
    return pd.to_numeric(column, errors="raise").to_numpy(dtype=float)


def _ids(n: int) -> str:
    """English subject for Q05 and Q06; the Korean sentences use the count instead."""
    return "1 id appears" if n == 1 else f"{n} ids appear"


def example_values(values: list[str], t) -> str:
    shown = ", ".join(f"'{value}'" for value in values[: config.EXAMPLE_VALUES_SHOWN])
    more = len(values) - config.EXAMPLE_VALUES_SHOWN
    return t("{shown} and {more} more", shown=shown, more=more) if more > 0 else shown
