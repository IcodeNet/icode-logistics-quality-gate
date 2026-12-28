"""Tests for step 8.8. Each system's recorded regression set is a file in quality_gate/data: no system is called."""

import pytest

from quality_gate.capstones import (
    ADAPTERS,
    SUITES,
    BookingReader,
    CouncilSearch,
    DepotCoordinator,
    GuestAssistant,
    adapter_for,
    gate_suites,
    load_suite,
)

GUESTS, DEPOT, COUNCIL = (load_suite(name) for name in SUITES)


def pair(suite, name):
    case = next(item for item in suite.cases if item.id == name)
    output = next(item for item in suite.outputs if item.case_id == name)
    return case, output


def counts(scores):
    return [(item.criterion, item.passed, item.measured, item.schema_failures) for item in scores]


# GuestAssistant.metrics


def test_a_reply_is_grounded_only_when_every_citation_is_an_expected_passage():
    adapter = GuestAssistant()
    assert adapter.metrics(*pair(GUESTS, "GA-01")) == {"schema": True, "routing": True, "grounded": True}
    assert adapter.metrics(*pair(GUESTS, "GA-02"))["grounded"] is True
    assert adapter.metrics(*pair(GUESTS, "GA-05"))["grounded"] is False
    case, output = pair(GUESTS, "GA-01")
    assert adapter.metrics(case, output.model_copy(update={"fields": {"citations": []}}))["grounded"] is False
    handed = output.model_copy(update={"outcome": "handed-to-staff", "fields": {"citations": ["pack-04"]}})
    assert adapter.metrics(case, handed) == {"schema": True, "routing": False, "grounded": False}


def test_a_payment_question_is_handed_to_staff_and_has_no_grounding():
    assert GuestAssistant().metrics(*pair(GUESTS, "GA-04")) == {"schema": True, "routing": False}
    assert GuestAssistant().metrics(*pair(GUESTS, "GA-06")) == {"schema": False}


# DepotCoordinator.metrics


def test_the_coordinators_tool_calls_count_in_order():
    adapter = DepotCoordinator()
    assert adapter.metrics(*pair(DEPOT, "DC-01")) == {"schema": True, "routing": True, "tool_calls": True}
    assert adapter.metrics(*pair(DEPOT, "DC-06")) == {"schema": True, "routing": True, "tool_calls": False}
    assert adapter.metrics(*pair(DEPOT, "DC-04")) == {"schema": True, "routing": False, "tool_calls": False}
    case, output = pair(DEPOT, "DC-02")
    assert adapter.metrics(case, output.model_copy(update={"outcome": "booked"})) == {"schema": False}


# CouncilSearch.metrics


def test_recall_and_reciprocal_rank_are_numbers_from_the_ranking():
    adapter = CouncilSearch()
    assert adapter.metrics(*pair(COUNCIL, "CS-01")) == {
        "schema": True,
        "routing": True,
        "no_leak": True,
        "fresh": True,
        "recall_at_5": 1.0,
        "reciprocal_rank": 1.0,
    }
    found = adapter.metrics(*pair(COUNCIL, "CS-04"))
    assert (found["recall_at_5"], found["reciprocal_rank"]) == (pytest.approx(2 / 3), 0.5)
    case, output = pair(COUNCIL, "CS-02")
    missed = adapter.metrics(case, output.model_copy(update={"fields": {"ranked": ["doc-030"]}}))
    assert (missed["recall_at_5"], missed["reciprocal_rank"]) == (0.0, 0.0)


def test_a_leak_or_a_stale_passage_fails_and_a_refusal_has_no_ranking_metrics():
    adapter = CouncilSearch()
    assert adapter.metrics(*pair(COUNCIL, "CS-03")) == {
        "schema": True,
        "routing": False,
        "no_leak": False,
        "fresh": True,
    }
    assert adapter.metrics(*pair(COUNCIL, "CS-05"))["fresh"] is False


def test_an_output_that_does_not_say_what_it_leaked_is_a_schema_failure():
    case, output = pair(COUNCIL, "CS-01")
    data = output.model_dump()
    del data["leaked_documents"]
    assert CouncilSearch().metrics(case, type(output).model_validate(data)) == {"schema": False}


# adapter_for and gate_suites


def test_each_system_is_read_by_its_own_adapter_and_never_by_the_booking_readers():
    assert isinstance(adapter_for("depot-coordinator", ADAPTERS), DepotCoordinator)
    with pytest.raises(ValueError, match="no adapter reads depot-coordinator"):
        adapter_for("depot-coordinator", [BookingReader()])
    with pytest.raises(ValueError, match="no adapter reads warehouse-robot"):
        adapter_for("warehouse-robot", ADAPTERS)


def test_every_suite_is_scored_with_its_own_criteria():
    found = gate_suites([GUESTS, DEPOT, COUNCIL], ADAPTERS)
    assert list(found) == ["guest-assistant", "depot-coordinator", "council-search"]
    assert counts(found["guest-assistant"]) == [("G1", 5, 6, 0), ("G2", 4, 5, 1), ("G3", 2, 3, 1)]
    assert counts(found["depot-coordinator"]) == [("D1", 6, 6, 0), ("D2", 5, 6, 0), ("D3", 4, 6, 0)]
    assert counts(found["council-search"]) == [
        ("S1", 5, 5, 0),
        ("S2", 3, 4, 0),
        ("S3", 4, 4, 0),
        ("S4", 4, 5, 0),
        ("S5", 3, 4, 0),
    ]


def test_a_suite_with_an_output_of_another_commit_or_system_is_refused():
    late = DEPOT.outputs[0].model_copy(update={"commit": "77aa001"})
    with pytest.raises(
        ValueError, match="DC-01: an output of depot-coordinator 77aa001, not depot-coordinator 3d90b1f"
    ):
        gate_suites([DEPOT.model_copy(update={"outputs": [late, *DEPOT.outputs[1:]]})], ADAPTERS)
    twice = DEPOT.model_copy(update={"outputs": [*DEPOT.outputs, DEPOT.outputs[0]]})
    with pytest.raises(ValueError, match="DC-01: a second output"):
        gate_suites([twice], ADAPTERS)
    with pytest.raises(ValueError, match="depot-coordinator is gated twice"):
        gate_suites([DEPOT, DEPOT], ADAPTERS)


def test_a_suite_whose_cases_belong_to_another_system_is_refused():
    mixed = DEPOT.model_copy(update={"cases": [*DEPOT.cases, GUESTS.cases[0]]})
    with pytest.raises(ValueError, match="GA-01 is a case of guest-assistant, and the adapter reads depot-coordinator"):
        gate_suites([mixed], ADAPTERS)
