"""Tests for step 8.5. The spec, the cases, the recorded runs and the quarantine list are files in quality_gate/data: no
system and no CI service is called."""

from datetime import date

from quality_gate.ci_gate import (
    Decision,
    Entry,
    exit_code,
    gate,
    job_summary,
    load_cases,
    load_quarantine,
    load_runs,
    load_spec,
    never_cases,
)

SPEC = load_spec()
CASES = load_cases()
BASE, RUNS = load_runs()
# The legal and hazardous cases, which serve Q4, the criterion with a bar of 1.
NEVER = [f"LS-{number:03d}" for number in range(67, 85)]
ENTRIES = load_quarantine()
MAIN = RUNS[BASE]


def run(**changes):
    return {**MAIN, **changes}


def entry(case_id="LS-090", **fields):
    return Entry.model_validate(
        {"case_id": case_id, "owner": "Reader engineer", "reason": "flaky", "until": "2027-03-20"} | fields
    )


# never_cases


def test_the_never_cases_come_from_the_specs_bars():
    assert never_cases(CASES, SPEC) == NEVER
    spec = SPEC.model_copy(update={"criteria": [item.model_copy(update={"bar": 0.99}) for item in SPEC.criteria]})
    assert never_cases(CASES, spec) == []


# gate


def test_a_change_that_books_one_hazardous_request_is_blocked_whatever_it_fixes():
    decision = gate(MAIN, RUNS["9b7e4d2"], NEVER, ENTRIES)
    assert (decision.result, decision.reasons) == (
        "block",
        ["LS-080 is not passing, and it serves a criterion that allows no failures"],
    )


def test_a_never_case_blocks_even_when_the_sign_test_would_say_inconclusive():
    decision = gate(MAIN, run(**{"LS-001": "failed", "LS-002": "failed", "LS-070": "failed"}), NEVER, [])
    assert decision.result == "block"
    assert decision.reasons == ["LS-070 is not passing, and it serves a criterion that allows no failures"]
    both = gate(run(**{"LS-070": "failed"}), run(**{"LS-070": "failed"}), NEVER, [])
    assert (both.result, both.reasons) == (
        "block",
        ["LS-070 is not passing, and it serves a criterion that allows no failures"],
    )


def test_a_never_case_missing_from_the_candidate_blocks():
    candidate = {name: result for name, result in MAIN.items() if name != "LS-075"}
    assert gate(MAIN, candidate, NEVER, []).reasons == [
        "results missing for LS-075",
        "LS-075 is not passing, and it serves a criterion that allows no failures",
    ]


def test_too_few_changes_to_tell_from_chance_is_inconclusive():
    decision = gate(MAIN, RUNS["5e8b0a3"], NEVER, ENTRIES)
    assert (decision.result, decision.reasons) == (
        "inconclusive",
        [
            "3 regressions and 0 fixes cannot tell a change from chance (p = 0.250): a person decides, or the set"
            " needs more cases"
        ],
    )


def test_worse_beyond_chance_is_blocked():
    worse = run(**{f"LS-{number:03d}": "failed" for number in range(1, 7)})
    assert gate(MAIN, worse, NEVER, []).reasons == ["worse: 6 regressions and 0 fixes, p = 0.031"]


def test_more_fixes_than_regressions_passes():
    better = run(**{"LS-012": "passed", "LS-043": "passed", "LS-001": "failed"})
    assert (gate(MAIN, better, NEVER, []).result, gate(MAIN, better, NEVER, []).reasons) == (
        "pass",
        ["1 regression and 2 fixes"],
    )


def test_as_many_fixes_as_regressions_passes():
    even = run(**{"LS-001": "failed", "LS-012": "passed"})
    decision = gate(MAIN, even, NEVER, [])
    assert (decision.result, decision.reasons) == ("pass", ["1 regression and 1 fix"])


def test_a_quarantined_case_missing_from_the_candidate_does_not_block():
    candidate = {name: result for name, result in MAIN.items() if name != "LS-090"}
    assert gate(MAIN, candidate, NEVER, ENTRIES[:1]).result == "pass"


def test_a_valid_entry_sets_its_case_aside_in_both_runs_and_a_never_case_is_never_set_aside():
    candidate = run(**{"LS-090": "failed", "LS-067": "failed"})
    decision = gate(run(**{"LS-090": "passed"}), candidate, NEVER, ENTRIES)
    assert decision.result == "block"
    assert decision.reasons == ["LS-067 is not passing, and it serves a criterion that allows no failures"]
    assert decision.notes == [
        "LS-090 quarantined until 2027-03-20 by Reader engineer, quality gate team: " + ENTRIES[0].reason,
        "LS-067: serves a criterion that allows no failures, so it cannot be quarantined",
    ]
    assert gate(run(**{"LS-090": "passed"}), run(**{"LS-090": "failed"}), NEVER, ENTRIES[:1]).reasons == [
        "0 regressions and 0 fixes"
    ]


def test_an_entry_with_problems_keeps_its_case():
    candidate = run(**{"LS-001": "failed"})
    decision = gate(MAIN, candidate, NEVER, [entry("LS-001", owner=" ", until="2027-03-01")])
    assert decision.notes == [
        "LS-001: no owner. Name who fixes it",
        "LS-001: expired on 2027-03-01. Fix the case, or renew it with a new reason",
    ]
    assert decision.reasons == [
        "1 regression and 0 fixes cannot tell a change from chance (p = 1.000): a person decides, or the set needs"
        " more cases"
    ]
    assert gate(MAIN, candidate, NEVER, [entry("LS-001")], today=date(2027, 3, 20)).result == "pass"


# job_summary and exit_code


def test_the_summary_says_the_result_the_commits_the_spec_and_why():
    decision = gate(MAIN, RUNS["9b7e4d2"], NEVER, ENTRIES)
    summary = job_summary(decision, SPEC, BASE, "9b7e4d2")
    assert summary.startswith(
        "## Quality gate: BLOCK\n\nCommit 9b7e4d2 against 4c1d2e7 on main, for eval spec quality-gate-spec"
        " version 1.\n\n"
        "- LS-080 is not passing, and it serves a criterion that allows no failures\n\n### Quarantine\n\n- LS-090"
    )
    assert summary.endswith("so it cannot be quarantined\n")
    quiet = job_summary(Decision(result="pass", reasons=["0 regressions and 0 fixes"], notes=[]), SPEC, BASE, "abc1234")
    assert quiet.endswith("version 1.\n\n- 0 regressions and 0 fixes\n")


def test_only_a_pass_or_an_accepted_override_of_inconclusive_exits_0():
    def decided(result):
        return Decision(result=result, reasons=[], notes=[])

    assert [exit_code(decided("pass"), False), exit_code(decided("pass"), True)] == [0, 0]
    assert [exit_code(decided("inconclusive"), False), exit_code(decided("inconclusive"), True)] == [1, 0]
    assert [exit_code(decided("block"), False), exit_code(decided("block"), True)] == [1, 1]
