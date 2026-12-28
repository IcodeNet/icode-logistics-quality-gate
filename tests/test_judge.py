"""Tests for step 8.4. The labelled samples, the judge's recorded verdicts and the planners' labels are files in
quality_gate/data: no model is called."""

from quality_gate.judge import (
    Row,
    accepted_slices,
    judge_regressions,
    lenience,
    load_cases,
    load_json,
    load_rows,
    note_marks,
)

OLD = load_rows("calibration-20261201.jsonl")
NEW = load_rows("calibration-20270301.jsonl")
CASES = load_cases()
VERDICTS = load_json("verdicts.json")["verdicts"]
PLANNER = load_json("planner-labels.json")
PINNED = ["channel:email", "channel:portal"]


def row(name, planner, judge, slice_="channel:email", model="claude-haiku-5-5-20261201"):
    return Row(id=name, slice=slice_, planner=planner, judge=judge, model=model)


def marks(accepted_on=PINNED, verdicts=VERDICTS, planner=PLANNER):
    return {item.case: (item.mark, item.by) for item in note_marks(CASES, verdicts, planner, accepted_on)}


# lenience and accepted_slices


def test_lenience_counts_the_planners_failed_notes_with_a_verdict():
    assert lenience(OLD) == {"channel:email": (2, 80), "channel:portal": (2, 50), "channel:whatsapp": (6, 30)}
    rows = [
        row("N1", "fail", "pass"),
        row("N2", "fail", "no verdict"),
        row("N3", None, "pass"),
        row("N4", "pass", "fail"),
    ]
    assert lenience(rows) == {"channel:email": (1, 1)}


def test_the_pinned_judge_is_accepted_where_the_planners_agree_with_it():
    assert accepted_slices(OLD) == PINNED
    assert accepted_slices(NEW) == ["channel:portal"]


def test_too_few_failed_notes_is_not_acceptance_even_with_none_lenient():
    rows = [row(f"N{number}", "fail", "fail") for number in range(19)]
    assert accepted_slices(rows) == []
    # 20 failed notes and none lenient: the interval still reaches 16.1%, above the 15% the rule allows.
    assert accepted_slices([*rows, row("N19", "fail", "fail")]) == []
    rows = [row(f"N{number}", "fail", "fail") for number in range(30)]
    assert accepted_slices(rows) == ["channel:email"]


# judge_regressions


def test_a_newer_snapshot_that_loses_a_slice_is_a_regression():
    assert judge_regressions(OLD, NEW) == [
        "channel:email: lenient on 2 of 80 failed notes with claude-haiku-5-5-20261201 and 9 of 80 with"
        " claude-haiku-5-5-20270301"
    ]


def test_a_slice_the_new_run_has_no_failed_notes_for_is_lost():
    new = [item for item in NEW if item.slice != "channel:portal"]
    assert judge_regressions(OLD, new)[-1] == (
        "channel:portal: lenient on 2 of 50 failed notes with claude-haiku-5-5-20261201 and 0 of 0 with"
        " claude-haiku-5-5-20270301"
    )


def test_a_slice_never_accepted_is_no_regression():
    assert all(not line.startswith("channel:whatsapp") for line in judge_regressions(OLD, NEW))


# note_marks


def test_every_judged_note_has_a_mark_and_who_gave_it():
    found = marks()
    assert len(found) == 56
    assert found["LS-052"] == ("fail", "judge")
    assert found["LS-060"] == ("fail", "planner")
    assert (found["LS-087"], found["LS-093"]) == ((None, None), (None, None))
    assert sum(by == "judge" for _, by in found.values()) == 36


def test_the_judge_is_never_used_on_a_slice_where_it_was_not_accepted():
    verdicts = {**VERDICTS, "LS-087": "pass", "LS-060": "pass"}
    found = marks(verdicts=verdicts)
    assert found["LS-087"] == (None, None)
    assert found["LS-060"] == ("fail", "planner")
    assert all(by != "judge" for name, (_, by) in found.items() if name in PLANNER and name != "LS-071")


def test_on_an_accepted_slice_the_judges_verdict_comes_before_a_planners_label():
    assert marks(planner={**PLANNER, "LS-052": "pass"})["LS-052"] == ("fail", "judge")


def test_no_verdict_falls_back_to_a_planner_and_never_counts_as_a_pass():
    assert marks()["LS-071"] == ("pass", "planner")
    planner = {name: label for name, label in PLANNER.items() if name != "LS-071"}
    assert marks(planner=planner)["LS-071"] == (None, None)


def test_a_judge_accepted_nowhere_leaves_every_note_to_the_planners():
    found = marks(accepted_on=[])
    assert all(by != "judge" for _, by in found.values())
    assert sum(mark is None for mark, _ in found.values()) == 56 - len(PLANNER)
