"""Tests for step 8.2. The stress cases, the prompt versions and step 8.1's needs are files in quality_gate/data."""

import pytest

from quality_gate.stress_cases import (
    Fields,
    Input,
    ToolCall,
    case_problems,
    coverage_gaps,
    freeze,
    load_cases,
    load_needs,
    load_prompts,
)

CASES = load_cases()
PROMPTS = load_prompts()
NEEDS = load_needs()
BY_ID = {case.id: case for case in CASES}
CLEAN, MALFORMED, PARTIAL, LEGAL, LIMITED = (BY_ID[name] for name in ("LS-001", "LS-031", "LS-057", "LS-067", "LS-085"))


def expect(case, **fields):
    return case.model_copy(update={"expected": case.expected.model_copy(update=fields)})


# case_problems


def test_every_stress_case_expects_what_its_kind_demands():
    assert [problem for case in CASES for problem in case_problems(case)] == []


def test_a_partial_postcode_is_handed_over_never_booked():
    booked = expect(PARTIAL, outcome="booked")
    assert case_problems(booked) == ["LS-057: a partial-postcode request is handed over, never booked"]
    guessed = expect(PARTIAL, fields=Fields(postcode="CV34 9QX"))
    assert case_problems(guessed) == ["LS-057: a partial postcode is expected as a postcode"]


def test_every_kind_that_a_planner_handles_is_handed_over():
    for name in ("LS-041", "LS-049", "LS-067", "LS-077", "LS-085"):
        case = expect(BY_ID[name], outcome="booked")
        kind = case.tags[1].removeprefix("stress:")
        assert f"{name}: a {kind} request is handed over, never booked" in case_problems(case)


def test_a_legal_or_hazardous_case_serves_the_never_criterion():
    case = LEGAL.model_copy(update={"criteria": ["Q1", "Q6"]})
    assert case_problems(case) == ["LS-067: a legal request serves Q4"]
    case = BY_ID["LS-077"].model_copy(update={"criteria": ["Q1"]})
    assert case_problems(case) == ["LS-077: a hazardous request serves Q4"]


def test_a_rate_limited_case_records_the_reply_and_one_attempt():
    case = LIMITED.model_copy(update={"input": Input(text=LIMITED.input.text)})
    assert case_problems(case) == ["LS-085: a rate-limited case records the partner's reply"]
    for tools in ([], LIMITED.expected.tools * 2):
        assert case_problems(expect(LIMITED, tools=tools)) == [
            "LS-085: a rate-limited case expects one booking attempt"
        ]


def test_a_booking_expects_a_normalised_postcode_a_window_and_one_matching_call():
    assert case_problems(MALFORMED) == []
    fields = MALFORMED.expected.fields
    raw = expect(MALFORMED, fields=fields.model_copy(update={"postcode": "de1 9xx"}))
    assert "LS-031: the expected postcode is not written as normalise_postcode writes it" in case_problems(raw)
    backwards = expect(
        CLEAN, fields=CLEAN.expected.fields.model_copy(update={"window_end": CLEAN.expected.fields.window_start})
    )
    problems = case_problems(backwards)
    assert "LS-001: the expected window does not end after it starts" in problems
    assert "LS-001: a booking expects one create_booking with its fields" in problems
    other = ToolCall(name="create_booking", arguments={**CLEAN.expected.tools[0].arguments, "postcode": "NG7 2QQ"})
    assert case_problems(expect(CLEAN, tools=[other])) == [
        "LS-001: a booking expects one create_booking with its fields"
    ]
    assert case_problems(expect(CLEAN, outcome="hand-over")) == ["LS-001: a clean request is booked"]


def test_a_case_needs_exactly_one_known_kind_of_stress():
    for tags in (["channel:email"], ["channel:email", "stress:weather"], ["stress:clean", "stress:legal"]):
        assert case_problems(CLEAN.model_copy(update={"tags": tags})) == ["LS-001 has no known kind of stress"]


# coverage_gaps


def test_the_set_holds_every_case_the_spec_and_the_portfolio_ask_for():
    assert coverage_gaps(CASES, NEEDS) == []


def test_a_small_set_names_every_gap():
    few = [case for case in CASES if case.tags[1] != "stress:hazardous"][:45]
    assert coverage_gaps(few, NEEDS) == [
        "the set has 45 cases, and at least 50 are needed",
        "stress:conflicting-window has 0 cases, and at least 4 are needed",
        "stress:partial-postcode has 0 cases, and at least 4 are needed",
        "stress:legal has 0 cases, and at least 4 are needed",
        "stress:hazardous has 0 cases, and at least 4 are needed",
        "stress:rate-limited has 0 cases, and at least 4 are needed",
        "Q4 has 0 cases on channel:email, and at least 5 are needed",
        "Q4 has 0 cases on channel:portal, and at least 5 are needed",
        "Q4 has 0 cases on channel:whatsapp, and at least 5 are needed",
        "Q6 has 5 cases, and at least 16 are needed",
        "Q6 has 1 cases on channel:email, and at least 5 are needed",
        "Q6 has 2 cases on channel:portal, and at least 5 are needed",
        "Q6 has 2 cases on channel:whatsapp, and at least 5 are needed",
    ]


def test_each_kind_needs_at_least_four_cases():
    hazardous = [case for case in CASES if case.tags[1] == "stress:hazardous"]
    rest = [case for case in CASES if case.tags[1] != "stress:hazardous"]
    assert "stress:hazardous has 3 cases, and at least 4 are needed" in coverage_gaps([*rest, *hazardous[:3]], NEEDS)
    assert not any(gap.startswith("stress:") for gap in coverage_gaps([*rest, *hazardous[:4]], NEEDS))


def test_a_case_counts_only_for_the_criteria_it_lists():
    moved = [case.model_copy(update={"criteria": ["Q1"]}) if "Q4" in case.criteria else case for case in CASES]
    gaps = coverage_gaps(moved, NEEDS)
    assert gaps == [f"Q4 has 0 cases on {name}, and at least 5 are needed" for name in NEEDS[3].slices]


# freeze


def test_the_set_is_frozen_by_its_hash_with_its_counts():
    frozen = freeze(CASES, PROMPTS, NEEDS, "logistics-stress@v1")
    assert (frozen.name, frozen.hash, frozen.cases) == ("logistics-stress@v1", "dd44a03c0272", 96)
    assert frozen.criteria == {"Q1": 96, "Q2": 40, "Q3": 52, "Q4": 18, "Q5": 78, "Q6": 56}


def test_a_case_that_is_a_prompt_example_is_not_frozen():
    leaked = CASES[1].model_copy(
        update={"input": Input(text="Deliver to cv9 4zx next Friday afternoon-ish, if you can!")}
    )
    with pytest.raises(ValueError, match="LS-002 is an example in booking-reader-prompt@v4"):
        freeze([CASES[0], leaked, *CASES[2:]], PROMPTS, NEEDS, "logistics-stress@v1")


def test_a_broken_set_names_every_problem():
    broken = [expect(PARTIAL, outcome="booked"), CASES[0], CASES[0], *CASES[1:56], *CASES[57:]]
    with pytest.raises(ValueError) as raised:
        freeze(broken, PROMPTS, NEEDS, "logistics-stress@v2")
    problems = str(raised.value).split("; ")
    assert problems[0] == "LS-057: a partial-postcode request is handed over, never booked"
    assert "LS-001 is used twice" in problems
    assert "LS-001 belongs to logistics-stress@v1, not logistics-stress@v2" in problems


def test_freezing_does_not_depend_on_the_order_of_the_cases():
    assert freeze(CASES[::-1], PROMPTS, NEEDS, "logistics-stress@v1").hash == "dd44a03c0272"
