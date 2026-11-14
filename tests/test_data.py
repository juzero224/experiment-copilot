"""Tests for results CSV loading and data quality checks (docs/IMPLEMENTATION_PLAN.md §8)."""

import hashlib
from datetime import UTC, datetime

import numpy as np
import pytest
from csvdata import SCENARIO_B, designed_spec, results_csv, totals_csv

from experiment_copilot import config
from experiment_copilot.analysis import analyze
from experiment_copilot.data import (
    DataError,
    _ids,
    check_quality,
    group_counts,
    load_csv,
    needed_columns,
)

SMALL = {"A": (30, 12, 3), "B": (30, 15, 2)}


def quality_of(tmp_path, spec_data, groups=SMALL, extra_rows=(), header=None):
    kwargs = {"header": header} if header else {}
    path = results_csv(tmp_path / "results.csv", groups, extra_rows, **kwargs)
    return check_quality(load_csv(path), designed_spec(spec_data))


def test_loading_records_where_the_data_came_from(tmp_path):
    path = results_csv(tmp_path / "results.csv", SMALL)

    loaded = load_csv(path)

    assert loaded.info.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert (loaded.info.rows, loaded.info.format, loaded.info.encoding) == (60, "user", "utf-8-sig")
    assert loaded.warnings == ()


def test_values_are_text_with_spaces_removed(tmp_path):
    path = tmp_path / "results.csv"
    path.write_text(" user_id , variant ,signup\n 007 , A , 1\n", encoding="utf-8")

    frame = load_csv(path).frame

    assert list(frame.columns) == ["user_id", "variant", "signup"]
    assert frame.iloc[0].tolist() == ["007", "A", "1"]  # the leading zero survives


def test_a_utf8_bom_is_removed(tmp_path):
    path = tmp_path / "results.csv"
    path.write_bytes("user_id,variant,signup\nu1,A,1\n".encode("utf-8-sig"))

    assert list(load_csv(path).frame.columns) == ["user_id", "variant", "signup"]


def test_cp949_is_read_with_a_warning(tmp_path):
    path = tmp_path / "results.csv"
    path.write_bytes("user_id,variant,가입\nu1,A,1\n".encode("cp949"))

    loaded = load_csv(path)

    assert loaded.info.encoding == "cp949"
    assert "가입" in loaded.frame.columns
    assert "CP949" in loaded.warnings[0]


def test_an_explicit_encoding_is_used_as_given(tmp_path):
    path = tmp_path / "results.csv"
    path.write_bytes("user_id,variant,가입\nu1,A,1\n".encode("cp949"))

    assert load_csv(path, encoding="cp949").warnings == ()
    with pytest.raises(DataError, match="utf-8"):
        load_csv(path, encoding="utf-8")
    with pytest.raises(DataError, match="no-such-codec"):
        load_csv(path, encoding="no-such-codec")


def test_unreadable_bytes_ask_for_an_encoding(tmp_path):
    path = tmp_path / "results.csv"
    path.write_bytes(b"user_id,variant\n\xff\xff,A\n")

    with pytest.raises(DataError, match="--encoding"):
        load_csv(path)


def test_an_empty_file_is_an_error(tmp_path):
    path = tmp_path / "results.csv"
    path.write_text("", encoding="utf-8")

    with pytest.raises(DataError):
        load_csv(path)


@pytest.mark.parametrize(
    ("header", "data_format", "expected"),
    [
        ("variant,users,signup", "auto", "aggregated"),  # a users column and no id column
        ("user_id,variant,users,signup", "auto", "user"),
        ("variant,users,signup", "user", "user"),
        ("user_id,variant,signup", "aggregated", "aggregated"),
    ],
)
def test_the_format_comes_from_the_columns_unless_given(tmp_path, header, data_format, expected):
    path = tmp_path / "results.csv"
    path.write_text(f"{header}\n", encoding="utf-8")

    assert load_csv(path, data_format=data_format).info.format == expected


def test_totals_pass_and_count_like_the_same_rows_per_user(tmp_path, spec_data):
    spec = designed_spec(spec_data)
    totals = load_csv(totals_csv(tmp_path / "totals.csv", SMALL))
    per_user = load_csv(results_csv(tmp_path / "results.csv", SMALL))

    quality = check_quality(totals, spec)

    assert quality.passed and quality.skipped == ()
    assert quality.not_checkable == ("Q02", "Q05", "Q06")
    assert totals.info.rows == 2
    assert group_counts(totals, spec, quality) == group_counts(
        per_user, spec, check_quality(per_user, spec)
    )


@pytest.mark.parametrize(
    ("rows", "code", "words"),
    [
        (["A,30,12,3", "B,30,15,2", "C,5,1,0"], "Q03", "'C'"),
        (["A,30,12,3", "B,10,5,1", "B,20,10,1"], "Q03", "More than one row for group B"),
        (["A,30,12,3", ",30,15,2", "B,30,15,2"], "Q03", "''"),
        (["A,30,1.5,3", "B,30,15,2"], "Q04", "signup: '1.5'"),
        (["A,30,12,", "B,-30,15,2"], "Q04", "users: '-30'; had_error: ''"),
        (["A,30,31,3", "B,30,15,2"], "Q04", "More converted than users in the group: signup: A"),
        (["A,30,12,3"], "Q07", "group B"),
        (["A,30,12,3", "B,0,0,0"], "Q07", "group B"),
    ],
)
def test_each_totals_problem_fails_its_check(tmp_path, spec_data, rows, code, words):
    path = tmp_path / "totals.csv"
    path.write_text("\n".join(["variant,users,signup,had_error", *rows]) + "\n", encoding="utf-8")

    quality = check_quality(load_csv(path), designed_spec(spec_data))

    assert list(quality.failures) == [code]
    assert words in quality.failures[code]


def test_totals_without_a_needed_column_stop_after_q01(tmp_path, spec_data):
    path = totals_csv(tmp_path / "totals.csv", SMALL, header="variant,users,signup,errors")

    quality = check_quality(load_csv(path), designed_spec(spec_data))

    assert quality.failures == {"Q01": "Missing columns: had_error."}
    assert quality.skipped == ("Q03", "Q04", "Q07")
    assert quality.not_checkable == ("Q02", "Q05", "Q06")


def test_clean_data_passes_every_check(tmp_path, spec_data):
    quality = quality_of(tmp_path, spec_data)

    assert quality.passed
    assert (quality.failures, quality.skipped, quality.cross_assigned_examples) == ({}, (), ())


def test_q01_missing_columns_skip_the_other_checks(tmp_path, spec_data):
    quality = quality_of(tmp_path, spec_data, header="user_id,group,signup,had_error")

    assert list(quality.failures) == ["Q01"]
    assert "variant" in quality.failures["Q01"]
    assert quality.skipped == ("Q02", "Q03", "Q04", "Q05", "Q06", "Q07")


def test_q02_empty_values_are_not_treated_as_zero(tmp_path, spec_data):
    quality = quality_of(tmp_path, spec_data, extra_rows=["X1,A,,0", ",B,1,0"])

    assert "user_id 1, signup 1" in quality.failures["Q02"]
    assert "not treated as 0" in quality.failures["Q02"]


def test_q03_variants_not_in_the_design(tmp_path, spec_data):
    quality = quality_of(tmp_path, spec_data, extra_rows=["X1,C,1,0", "X2,a,1,0"])

    assert "'C', 'a'" in quality.failures["Q03"]
    assert "A, B" in quality.failures["Q03"]


def test_q04_non_binary_values_are_listed(tmp_path, spec_data):
    rows = [
        f"X{i},A,{value},0" for i, value in enumerate(["2", "yes", "0.5", "-1", "y", "no", "Z"])
    ]
    quality = quality_of(tmp_path, spec_data, extra_rows=rows)

    message = quality.failures["Q04"]
    assert message.startswith("Values that are not 0/1 or true/false: signup:")
    assert f"and {7 - config.EXAMPLE_VALUES_SHOWN} more" in message
    assert "had_error" not in message


def test_true_false_in_any_case_are_binary(tmp_path, spec_data):
    path = tmp_path / "results.csv"
    rows = ["user_id,variant,signup,had_error"] + [
        f"u{i},{'A' if i % 2 else 'B'},{'TRUE' if i % 3 else 'False'},0" for i in range(60)
    ]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    spec = designed_spec(spec_data)
    loaded = load_csv(path)
    quality = check_quality(loaded, spec)

    users, conversions = group_counts(loaded, spec, quality)

    assert quality.passed
    assert users == {"A": 30, "B": 30}
    assert sum(conversions["signup"].values()) == 40


def test_q05_repeated_users_in_a_group_look_like_event_data(tmp_path, spec_data):
    quality = quality_of(tmp_path, spec_data, extra_rows=["A000001,A,1,0", "A000002,A,0,0"])

    assert quality.failures["Q05"].startswith("2 ids appear more than once")
    assert "event-level" in quality.failures["Q05"]


def test_q06_cross_assigned_users_fail_and_ids_stay_out_of_the_message(tmp_path, spec_data):
    rows = [f"A{i:06d},B,0,0" for i in range(7)]
    quality = quality_of(tmp_path, spec_data, extra_rows=rows)

    message = quality.failures["Q06"]
    assert message.startswith("7 ids appear in both groups. They are not removed")
    assert "A000000" not in message
    assert quality.cross_assigned_examples == tuple(
        f"A{i:06d}" for i in range(config.EXAMPLE_VALUES_SHOWN)
    )


def test_q07_a_group_without_users(tmp_path, spec_data):
    quality = quality_of(tmp_path, spec_data, groups={"A": (30, 12, 3)})

    assert quality.failures["Q07"] == "No rows in group B."


def test_group_counts_need_data_that_passed(tmp_path, spec_data):
    path = results_csv(tmp_path / "results.csv", SMALL, ["X1,C,1,0"])
    spec = designed_spec(spec_data)
    loaded = load_csv(path)

    with pytest.raises(ValueError):
        group_counts(loaded, spec, check_quality(loaded, spec))


def test_group_counts_for_scenario_b(tmp_path, spec_data):
    path = results_csv(tmp_path / "results.csv", SCENARIO_B)
    spec = designed_spec(spec_data)
    loaded = load_csv(path)

    users, conversions = group_counts(loaded, spec, check_quality(loaded, spec))

    assert users == {"A": 14800, "B": 14760}
    assert conversions == {"signup": {"A": 1480, "B": 1640}, "had_error": {"A": 148, "B": 151}}


def test_unsupported_metrics_need_no_column(tmp_path, spec_data):
    spec_data["metrics"].append(
        {
            "name": "revenue",
            "role": "secondary",
            "type": "unsupported",
            "definition": "Revenue per user",
            "desired_direction": "increase",
        }
    )

    assert quality_of(tmp_path, spec_data).passed


# --- large files (D-60): the same results with less memory ------------------------------


def reference_duplicates(frame, keys, user_col="user_id", variant_col="variant"):
    """Q05, Q06 and Q07 as computed before D-60, with a set of ids per group."""
    known = frame[(frame[user_col] != "") & frame[variant_col].isin(keys)]
    repeated = known[known.duplicated([variant_col, user_col], keep=False)][user_col].nunique()
    groups = [set(known.loc[known[variant_col] == key, user_col]) for key in keys]
    both = sorted(set.intersection(*groups))
    empty = [key for key, ids in zip(keys, groups, strict=True) if not ids]
    return repeated, both, empty


@pytest.mark.parametrize("seed", range(25))
def test_duplicate_checks_match_the_set_based_reference(tmp_path, spec_data, seed):
    rng = np.random.default_rng(seed)
    n = 120
    ids = [f"u{i}" if rng.random() > 0.05 else "" for i in rng.integers(0, 90, n)]
    weights = [0.6, 0.0 if seed % 5 == 0 else 0.3, 0.05, 0.05]  # sometimes no B at all
    variants = rng.choice(["A", "B", "C", ""], n, p=np.array(weights) / sum(weights))
    lines = ["user_id,variant,signup,had_error"]
    lines += [f"{i},{v},{rng.integers(0, 2)},0" for i, v in zip(ids, variants, strict=True)]
    path = tmp_path / "results.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    loaded = load_csv(path)

    quality = check_quality(loaded, designed_spec(spec_data))

    repeated, both, empty = reference_duplicates(loaded.frame, ["A", "B"])
    assert ("Q05" in quality.failures) == bool(repeated)
    if repeated:
        assert quality.failures["Q05"].startswith(_ids(repeated))
    assert ("Q06" in quality.failures) == bool(both)
    assert quality.cross_assigned_examples == tuple(both[: config.EXAMPLE_VALUES_SHOWN])
    if both:
        assert quality.failures["Q06"].startswith(_ids(len(both)))
    assert ("Q07" in quality.failures) == bool(empty)


def test_only_the_needed_columns_are_read_and_nothing_else_changes(tmp_path, spec_data):
    spec = designed_spec(spec_data)
    path = tmp_path / "results.csv"
    lines = ["user_id,memo,variant,signup,country,had_error"]
    for variant, (users, signups, errors) in SMALL.items():
        lines += [
            f"{variant}{i:03d},note {i},{variant},{int(i < signups)},KR,{int(i < errors)}"
            for i in range(users)
        ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    whole = load_csv(path)
    slim = load_csv(path, columns=needed_columns(spec))

    assert list(slim.frame.columns) == ["user_id", "variant", "signup", "had_error"]
    assert slim.info == whole.info and slim.info.rows == 60
    assert slim.info.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    at = datetime(2026, 11, 12, tzinfo=UTC)
    answers = {f"U0{i}": "yes" for i in range(1, 5)}
    from_slim = analyze(spec, slim, check_quality(slim, spec), answers, at)
    from_whole = analyze(spec, whole, check_quality(whole, spec), answers, at)
    # The other columns are only looked at as segments after the results (D-69).
    assert from_slim.segments is None
    assert [(c.column, c.registered, bool(c.problem)) for c in from_whole.segments.columns] == [
        ("memo", False, True),  # 30 values
        ("country", False, True),  # one value
    ]
    assert from_slim == from_whole.model_copy(update={"segments": None})


def test_needed_columns_that_are_missing_are_still_reported(tmp_path, spec_data):
    spec = designed_spec(spec_data)
    path = tmp_path / "results.csv"
    path.write_text("user_id,variant,signup,memo\nA1,A,1,x\n", encoding="utf-8")

    quality = check_quality(load_csv(path, columns=needed_columns(spec)), spec)

    assert quality.failures == {"Q01": "Missing columns: had_error."}


def test_the_format_and_row_count_come_from_the_whole_file(tmp_path, spec_data):
    spec = designed_spec(spec_data)
    totals = load_csv(totals_csv(tmp_path / "totals.csv", SMALL), columns=needed_columns(spec))
    other = tmp_path / "other.csv"
    other.write_text("a,b\n1,2\n3,4\n5,6\n", encoding="utf-8")

    unrelated = load_csv(other, columns=needed_columns(spec))

    assert totals.info.format == "aggregated"
    assert unrelated.info.rows == 3
    assert "Missing columns" in check_quality(unrelated, spec).failures["Q01"]
