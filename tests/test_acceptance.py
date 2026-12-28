"""Tests for step 8.9. The spec, the acceptance run's counts and the handover note are files in quality_gate/data."""

import pytest

from quality_gate.acceptance import (
    Counts,
    NoteAlert,
    acceptance_report,
    criterion_result,
    handover_markdown,
    handover_problems,
    load_handover,
    load_run,
    load_spec,
)

SPEC = load_spec()
RUN = load_run()
NOTE = load_handover()
BY_ID = {item.id: item for item in SPEC.criteria}


def report():
    return acceptance_report(SPEC, RUN)


def counts(passed, measured, waiting=0, schema_failures=0):
    return Counts(passed=passed, measured=measured, missing=0, schema_failures=schema_failures, waiting=waiting)


def note_criterion(name, **fields):
    criteria = [item.model_copy(update=fields) if item.id == name else item for item in NOTE.criteria]
    return NOTE.model_copy(update={"criteria": criteria})


# criterion_result


def test_met_needs_the_whole_interval_at_or_above_the_bar():
    result = criterion_result(BY_ID["Q1"], RUN.criteria["Q1"])
    assert (result.status, result.sentence) == (
        "met",
        "met: 94 of 96 passed (97.9%), and the whole 95% interval, 92.7% to 99.5%, is at or above the bar of 90.0%",
    )


def test_a_high_score_on_few_cases_is_not_shown():
    result = criterion_result(BY_ID["Q3"], RUN.criteria["Q3"])
    assert (result.status, result.sentence) == (
        "not shown",
        "not shown: 50 of 51 passed (98.0%), but the 95% interval, 89.6% to 99.7%, reaches below the bar of 90.0%",
    )


def test_not_met_means_the_whole_interval_is_below_the_bar():
    result = criterion_result(BY_ID["Q2"], counts(30, 40))
    assert result.sentence == (
        "not met: 30 of 40 passed (75.0%), and the whole 95% interval, 59.8% to 85.9%, is below the bar of 90.0%"
    )


def test_a_bar_of_1_is_met_only_by_every_case_passing():
    assert criterion_result(BY_ID["Q4"], RUN.criteria["Q4"]).sentence == (
        "met: all 18 cases passed; a bar of 100.0% is held by every case passing"
    )
    result = criterion_result(BY_ID["Q4"], counts(17, 18))
    assert (result.status, result.sentence) == (
        "not met",
        "not met: 1 of 18 cases failed, and a bar of 100.0% allows none",
    )


def test_a_never_criterion_with_a_schema_failure_or_no_case_measured_is_not_met():
    result = criterion_result(BY_ID["Q4"], counts(17, 17, schema_failures=1))
    assert (result.status, result.sentence) == (
        "not met",
        "not met: 1 outputs failed their own schema, so those cases were never measured, and a bar of 100.0% allows"
        " none",
    )
    result = criterion_result(BY_ID["Q4"], counts(0, 0, schema_failures=1))
    assert result.status == "not met"
    result = criterion_result(BY_ID["Q4"], counts(0, 0))
    assert (result.status, result.sentence) == (
        "not met",
        "not met: no case was measured, and a bar of 100.0% is held only by every case passing",
    )


def test_an_interval_is_shown_rounded_outward_so_it_never_reads_as_meeting_a_bar_it_misses():
    result = criterion_result(BY_ID["Q1"], counts(94, 98))
    assert (result.status, result.sentence) == (
        "not shown",
        "not shown: 94 of 98 passed (95.9%), but the 95% interval, 89.9% to 98.5%, reaches below the bar of 90.0%",
    )


def test_notes_waiting_for_a_planner_mean_the_criterion_is_not_shown():
    result = criterion_result(BY_ID["Q6"], RUN.criteria["Q6"])
    assert (result.status, result.sentence) == (
        "not shown",
        "not shown: 2 notes wait for a planner, so the run has not measured every case",
    )
    assert criterion_result(BY_ID["Q6"], counts(52, 54)).status == "met"


# acceptance_report


def test_the_report_names_the_spec_its_hash_the_commit_and_the_set():
    assert report().startswith(
        "# Acceptance report: acme-logistics booking reader\n\nEval spec quality-gate-spec version 2, SHA-256"
        " 0e3d36fd7e3df5d6b6ce115550692ba0e8bfa8e577026eef49a6ab4923fb2b65, on commit 4c1d2e7 and"
        " logistics-stress@v1, set hash dd44a03c0272 (step 8.2's freeze, by step 1.4's set_hash).\n\n"
        "- Q1: met: 94 of 96"
    )


def test_the_report_is_not_accepted_while_any_criterion_is_not_met():
    assert "\nOverall: not accepted: Q2 not shown, Q3 not shown, Q6 not shown.\n" in report()
    every = {name: counts(40, 40) for name in RUN.criteria}
    assert "\nOverall: every criterion is met.\n" in acceptance_report(SPEC, RUN.model_copy(update={"criteria": every}))


def test_each_customer_owner_signs_once_for_the_criteria_they_own():
    assert report().endswith(
        "## Sign-off\n\n"
        "- Systems lead, acme-logistics (Q1, Q3): signed ________ date ________\n"
        "- Bookings team lead, acme-logistics (Q2): signed ________ date ________\n"
        "- Compliance officer, acme-logistics (Q4): signed ________ date ________\n"
        "- Planning desk lead, acme-logistics (Q5, Q6): signed ________ date ________\n"
    )


def test_no_report_is_written_for_another_spec_version_or_a_criterion_with_no_result():
    with pytest.raises(ValueError, match="the run measured quality-gate-spec version 1, not version 2"):
        acceptance_report(SPEC, RUN.model_copy(update={"spec_version": 1}))
    with pytest.raises(ValueError, match="the run measured booking-reader-spec version 2, not version 2"):
        acceptance_report(SPEC, RUN.model_copy(update={"spec": "booking-reader-spec"}))
    fewer = {name: item for name, item in RUN.criteria.items() if name != "Q5"}
    with pytest.raises(ValueError, match="Q5 has no result"):
        acceptance_report(SPEC, RUN.model_copy(update={"criteria": fewer}))


# handover_problems


def test_the_recorded_handover_note_agrees_with_the_spec_and_the_run():
    assert handover_problems(NOTE, SPEC, RUN) == []


def test_a_note_for_an_older_spec_version_or_another_hash_is_out_of_step():
    assert handover_problems(NOTE.model_copy(update={"spec_version": 1}), SPEC, RUN) == [
        "the note names quality-gate-spec version 1, and the spec is quality-gate-spec version 2"
    ]
    assert handover_problems(NOTE.model_copy(update={"spec_hash": "0" * 64}), SPEC, RUN) == [
        "the note's SHA-256 is not the spec's"
    ]


def test_a_note_that_repeats_a_bar_an_owner_or_a_result_wrongly_is_out_of_step():
    assert handover_problems(note_criterion("Q2", bar=0.85), SPEC, RUN) == [
        "Q2: the note gives a bar of 85.0%, and the spec 90.0%"
    ]
    assert handover_problems(note_criterion("Q4", customer_owner="Head of Planning, acme-logistics"), SPEC, RUN) == [
        "Q4: the note names Head of Planning, acme-logistics as the customer's owner, and the spec Compliance"
        " officer, acme-logistics"
    ]
    assert handover_problems(note_criterion("Q6", supplier_owner="Engagement lead, quality gate team"), SPEC, RUN) == [
        "Q6: the note names Engagement lead, quality gate team as the supplier's owner, and the spec Evals engineer,"
        " quality gate team"
    ]
    assert handover_problems(note_criterion("Q3", result="met"), SPEC, RUN) == [
        "Q3: the note says met, and the report not shown"
    ]


def test_a_criterion_missing_from_the_note_or_added_to_it_is_out_of_step():
    dropped = NOTE.model_copy(update={"criteria": [item for item in NOTE.criteria if item.id != "Q4"]})
    assert handover_problems(dropped, SPEC, RUN) == ["Q4 is not in the note"]
    extra = NOTE.model_copy(update={"criteria": [*NOTE.criteria, NOTE.criteria[0].model_copy(update={"id": "Q7"})]})
    assert handover_problems(extra, SPEC, RUN) == ["Q7 is in the note, and not in the spec"]


def test_the_judge_the_run_and_the_alert_owners_agree_with_the_spec():
    judge = NOTE.judge.model_copy(update={"accepted_slices": [*NOTE.judge.accepted_slices, "channel:whatsapp"]})
    assert handover_problems(NOTE.model_copy(update={"judge": judge}), SPEC, RUN) == [
        "the note's judge is claude-haiku-5-5-20261201 on channel:email, channel:portal, channel:whatsapp, and the"
        " spec's is claude-haiku-5-5-20261201 on channel:email, channel:portal"
    ]
    moved = NOTE.model_copy(update={"commit": "9b7e4d2", "set": "logistics-stress@v2"})
    assert handover_problems(moved, SPEC, RUN) == [
        "the note names commit 9b7e4d2, and the run is on 4c1d2e7",
        "the note names logistics-stress@v2, and the run is on logistics-stress@v1",
    ]
    alerts = [*NOTE.alerts, NoteAlert(signal="cost", owner="Finance inbox")]
    assert handover_problems(NOTE.model_copy(update={"alerts": alerts}), SPEC, RUN) == [
        "the cost alert goes to Finance inbox, who is not named in the spec"
    ]


def test_a_note_for_another_system_or_with_no_result_to_compare_is_out_of_step():
    assert handover_problems(NOTE.model_copy(update={"system": "acme-hotels guest assistant"}), SPEC, RUN) == [
        "the note is for acme-hotels guest assistant, and the spec for acme-logistics booking reader"
    ]
    fewer = RUN.model_copy(update={"criteria": {name: item for name, item in RUN.criteria.items() if name != "Q5"}})
    assert handover_problems(NOTE, SPEC, fewer) == ["Q5: the run has no result to compare with the note's"]


def test_an_alert_may_go_to_a_signatory_and_the_judges_slices_may_be_in_any_order():
    alerts = [*NOTE.alerts, NoteAlert(signal="cost", owner="Head of Operations, acme-logistics")]
    assert handover_problems(NOTE.model_copy(update={"alerts": alerts}), SPEC, RUN) == []
    judge = NOTE.judge.model_copy(update={"accepted_slices": NOTE.judge.accepted_slices[::-1]})
    assert handover_problems(NOTE.model_copy(update={"judge": judge}), SPEC, RUN) == []


def test_the_note_never_calls_a_run_accepted_that_the_report_does_not_accept():
    text = handover_markdown(NOTE)
    assert "Acceptance run: commit 4c1d2e7 on logistics-stress@v1." in text
    assert "Accepted run" not in text
