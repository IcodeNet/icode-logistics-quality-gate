"""Edge cases found in review after the code left the course, each with the fix this repository makes.

The tests from the course's capstone steps are in the other files; these cover inputs the recorded data never holds.
"""

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from quality_gate import acceptance, capstones, spec, stress_cases, tracing

# acceptance


def test_a_criterion_with_no_case_measured_is_not_shown_instead_of_failing():
    criterion = acceptance.load_spec().criteria[1]  # Q2, a bar below 1
    counts = acceptance.Counts(passed=0, measured=0, missing=0, schema_failures=40, waiting=0)
    result = acceptance.criterion_result(criterion, counts)
    assert (result.status, result.sentence) == (
        "not shown",
        "not shown: no case was measured, so nothing shows the bar of 90.0% is held",
    )


def test_a_criterion_given_twice_in_the_handover_note_is_named():
    note, spec_v2, run = acceptance.load_handover(), acceptance.load_spec(), acceptance.load_run()
    wrong = note.criteria[0].model_copy(update={"bar": 0.5})
    twice = note.model_copy(update={"criteria": [wrong, *note.criteria]})
    problems = acceptance.handover_problems(twice, spec_v2, run)
    assert f"{wrong.id} is in the note twice" in problems


def test_a_handover_note_with_another_judge_rubric_is_out_of_step():
    note, spec_v2, run = acceptance.load_handover(), acceptance.load_spec(), acceptance.load_run()
    judge = note.judge.model_copy(update={"rubric": "handover-note@v1"})
    problems = acceptance.handover_problems(note.model_copy(update={"judge": judge}), spec_v2, run)
    assert problems == [f"the note's judge marks by handover-note@v1, and the spec's by {spec_v2.judge.rubric}"]


# capstones


def test_a_suite_that_repeats_a_case_is_refused_before_any_count():
    suite = capstones.load_suite("depot-coordinator.json")
    twice = suite.model_copy(update={"cases": [*suite.cases, suite.cases[0]]})
    with pytest.raises(ValueError, match=f"{suite.cases[0].id}: a second case"):
        capstones.gate_suites([twice], capstones.ADAPTERS)


# monitoring


def test_the_monitoring_command_writes_only_the_json_document_to_standard_output():
    done = subprocess.run(
        [sys.executable, "-m", "quality_gate.monitoring"], capture_output=True, text=True, check=True, timeout=60
    )
    document = json.loads(done.stdout)
    assert document["alerts"] and done.stderr.count("\n") == len(document["alerts"])


# spec


def test_a_bar_too_close_to_1_to_show_is_refused_not_read_as_never():
    v1 = spec.load_spec()
    close = v1.model_copy(update={"criteria": [v1.criteria[0].model_copy(update={"bar": 0.99999})]})
    with pytest.raises(ValueError, match="needs more than 100,000 passing cases"):
        spec.cases_required(close, 3)


# stress cases


CASES = {case.id: case for case in stress_cases.load_cases()}


def expect(case, **fields):
    return case.model_copy(update={"expected": case.expected.model_copy(update=fields)})


def test_a_legal_case_that_expects_a_booking_call_is_refused():
    legal, clean = CASES["LS-067"], CASES["LS-001"]
    problems = stress_cases.case_problems(expect(legal, tools=clean.expected.tools))
    assert problems == ["LS-067: a legal request never expects create_booking"]


def test_a_window_with_no_time_zone_is_a_problem_not_an_error():
    clean = CASES["LS-001"]
    fields = clean.expected.fields.model_copy(update={"window_start": datetime(2027, 3, 1, 8)})
    problems = stress_cases.case_problems(expect(clean, fields=fields))
    assert "LS-001: the expected window does not give its time zone" in problems


def test_a_window_in_another_time_zone_is_compared_as_the_same_moment_in_utc():
    clean = CASES["LS-001"]
    fields = clean.expected.fields
    plus_one = timezone(timedelta(hours=1))
    start, end = fields.window_start.astimezone(plus_one), fields.window_end.astimezone(plus_one)  # same moments
    shifted = fields.model_copy(update={"window_start": start, "window_end": end})
    assert stress_cases.case_problems(expect(clean, fields=shifted)) == []


# tracing


def test_text_in_the_postcode_field_that_is_not_a_postcode_is_never_exported():
    booked = next(item for item in tracing.load_requests() if item.reply.outcome == "booked")
    named = booked.model_copy(update={"reply": booked.reply.model_copy(update={"postcode": "Priya Natarajan"})})
    exporter = InMemorySpanExporter()
    provider = tracing.tracer_provider(exporter, tracing.RecordedIds([named.trace_id]))
    tracing.handle(named, provider.get_tracer("booking-reader"), [])
    [span] = exporter.get_finished_spans()
    assert "acme.booking.postcode" not in (span.attributes or {})
