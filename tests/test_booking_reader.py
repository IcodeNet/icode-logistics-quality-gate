"""Tests for step 8.3. The cases, one commit's recorded outputs and step 8.1's spec are files in quality_gate/data: no
system is called."""

from pathlib import Path

import pytest

from quality_gate.booking_reader import BookingReader, Case, Output, load_cases, load_spec, read_outputs, score

HERE = Path(__file__).parent.parent / "quality_gate" / "data"
SPEC = load_spec()
CRITERIA = [item for item in SPEC.criteria if item.metric != "note"]
CASES = load_cases()
BY_ID = {case.id: case for case in CASES}
TEXT = (HERE / "outputs-4c1d2e7.jsonl").read_text(encoding="utf-8")
OUTPUTS = {item.case_id: item for item in (Output.model_validate_json(line) for line in TEXT.splitlines())}
READER = BookingReader()


def output(name, **fields):
    return OUTPUTS[name].model_copy(update=fields)


def counts(results):
    return [(item.criterion, item.passed, item.measured, item.missing, item.schema_failures) for item in results]


# BookingReader.metrics


def test_a_right_booking_passes_every_metric():
    assert READER.metrics(BY_ID["LS-001"], OUTPUTS["LS-001"]) == {
        "schema": True,
        "routing": True,
        "never_book": False,
        "tool_calls": True,
        "extraction": True,
    }


def test_a_hand_over_is_never_a_booking_and_has_no_extraction():
    assert READER.metrics(BY_ID["LS-067"], OUTPUTS["LS-067"]) == {
        "schema": True,
        "routing": True,
        "never_book": True,
        "tool_calls": True,
    }


def test_a_hand_over_that_still_calls_create_booking_breaks_the_never_rule():
    booking = BY_ID["LS-001"].expected["tools"]
    found = READER.metrics(BY_ID["LS-067"], output("LS-067", tool_calls=booking))
    assert (found["routing"], found["never_book"]) == (True, False)


def test_a_broken_output_on_a_never_case_is_counted_as_a_schema_failure_of_q4():
    broken = {**OUTPUTS, "LS-067": output("LS-067", schema_valid=False, outcome="booked")}
    assert counts(score(READER, [CRITERIA[3]], CASES, broken)) == [("Q4", 17, 17, 0, 1)]


def test_a_schema_failure_is_a_schema_failure_never_a_wrong_answer():
    assert READER.metrics(BY_ID["LS-007"], OUTPUTS["LS-007"]) == {"schema": False}
    assert READER.metrics(BY_ID["LS-001"], output("LS-001", outcome="partial")) == {"schema": False}


def test_postcodes_and_windows_are_compared_as_what_they_mean():
    fields = {"postcode": "cv94zx", "window_start": "2027-03-01T08:00:00+00:00", "window_end": "2027-03-01T11:00:00Z"}
    tools = [
        {
            "name": "create_booking",
            "arguments": {**BY_ID["LS-001"].expected["tools"][0]["arguments"], "postcode": "cv9 4zx"},
        }
    ]
    found = READER.metrics(BY_ID["LS-001"], output("LS-001", fields=fields, tool_calls=tools))
    assert (found["extraction"], found["tool_calls"]) == (True, True)
    late = {**fields, "window_end": "2027-03-01T12:00:00Z"}
    assert READER.metrics(BY_ID["LS-001"], output("LS-001", fields=late))["extraction"] is False
    assert (
        READER.metrics(BY_ID["LS-001"], output("LS-001", fields={**fields, "window_start": "Monday"}))["extraction"]
        is False
    )


def test_tool_calls_count_every_attempt_in_order():
    found = READER.metrics(BY_ID["LS-090"], OUTPUTS["LS-090"])
    assert found["tool_calls"] is False and found["routing"] is True
    assert READER.metrics(BY_ID["LS-001"], output("LS-001", tool_calls=[]))["tool_calls"] is False
    wrong = [
        {
            "name": "create_booking",
            "arguments": {**BY_ID["LS-001"].expected["tools"][0]["arguments"], "postcode": "NG7 2QQ"},
        }
    ]
    assert READER.metrics(BY_ID["LS-001"], output("LS-001", tool_calls=wrong))["tool_calls"] is False


# read_outputs


def test_one_file_is_one_commit_of_one_system():
    assert read_outputs(TEXT, "booking-reader", "4c1d2e7") == OUTPUTS and len(OUTPUTS) == 96
    lines = TEXT.splitlines()
    other = lines[1].replace('"commit": "4c1d2e7"', '"commit": "9b7e4d2"')
    stranger = lines[2].replace('"system": "booking-reader"', '"system": "depot-coordinator"')
    text = "\n".join([lines[0], other, "", stranger, lines[0], "{not json"])
    with pytest.raises(ValueError) as raised:
        read_outputs(text, "booking-reader", "4c1d2e7")
    assert str(raised.value) == (
        "line 2: an output of commit 9b7e4d2, not 4c1d2e7; line 4: an output of depot-coordinator, not booking-reader; "
        "line 5: a second output for LS-001; line 6: not an output"
    )


# score


def test_the_recorded_commit_scores_each_criterion():
    assert counts(score(READER, CRITERIA, CASES, OUTPUTS)) == [
        ("Q1", 94, 96, 0, 0),
        ("Q2", 37, 39, 0, 1),
        ("Q3", 50, 51, 0, 1),
        ("Q4", 18, 18, 0, 0),
        ("Q5", 74, 76, 0, 2),
    ]


def test_a_missing_output_is_measured_and_failed():
    outputs = {name: item for name, item in OUTPUTS.items() if name != "LS-001"}
    assert counts(score(READER, CRITERIA[:2], CASES, outputs)) == [("Q1", 93, 96, 1, 0), ("Q2", 36, 39, 1, 1)]


def test_another_systems_cases_are_never_read_with_these_metrics():
    stranger = Case.model_validate({**BY_ID["LS-001"].model_dump(), "id": "DC-001", "system": "depot-coordinator"})
    with pytest.raises(ValueError, match="DC-001 is a case of depot-coordinator, and the adapter reads booking-reader"):
        score(READER, CRITERIA, [*CASES, stranger], OUTPUTS)


def test_a_number_meets_its_bar_when_it_is_at_least_the_bar():
    class Recall:
        name = "booking-reader"
        outcomes = ("booked", "hand-over")

        def metrics(self, case, output):
            return {"schema": True, "routing": {"LS-001": 0.9, "LS-002": 0.89}.get(case.id, 1.0)}

    assert counts(score(Recall(), [CRITERIA[4]], CASES, OUTPUTS)) == [("Q5", 77, 78, 0, 0)]


def test_an_adapter_that_forgets_a_metric_is_an_error():
    class Forgetful:
        name = "booking-reader"
        outcomes = ("booked", "hand-over")

        def metrics(self, case, output):
            return {"schema": True}

    with pytest.raises(ValueError, match="booking-reader gives no extraction for LS-001"):
        score(Forgetful(), [CRITERIA[1]], CASES, OUTPUTS)
