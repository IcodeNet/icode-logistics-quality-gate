"""Step 8.5: the acme-logistics AI quality gate in CI.

Every pull request to the booking reader records its outputs on logistics-stress@v1, and the gate compares them with
the baseline from main, case by case, as Module 3 does. This step puts Module 3's parts together for the capstone:
the cases that allow no failure come from the spec itself, flaky cases are set aside only by a valid entry with an
owner, the decision follows the exact sign test, and the job writes its step summary and exits so GitHub Actions
shows the result. `runs.json` holds each recorded run's results by case. Every case and commit is invented. Run it
with `python -m quality_gate.ci_gate`.
"""

import json
import math
import os
import sys
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).parent / "data"
ALPHA = 0.05
# Step 3.3's limit: a case is set aside for at most 30 days.
MAX_DAYS = 30
# The day the recorded runs are gated, so every test gives the same answer.
TODAY = date(2027, 3, 8)


class Criterion(BaseModel):
    """A criterion of step 8.1's spec, read for its id and bar. Given."""

    model_config = ConfigDict(extra="allow", frozen=True)

    id: str
    bar: float


class EvalSpec(BaseModel):
    """Step 8.1's spec, read for its criteria. Given."""

    model_config = ConfigDict(extra="allow", frozen=True)

    id: str
    version: int
    criteria: list[Criterion]


class Case(BaseModel):
    """A golden case, read for its id and criteria. Given."""

    model_config = ConfigDict(extra="allow", frozen=True)

    id: str
    criteria: list[str]


class Entry(BaseModel):
    """One entry of the quarantine list, as step 3.3 writes it. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    owner: str
    reason: str
    until: date


class Decision(BaseModel):
    """The gate's decision, its reasons, and the quarantine notes, in words. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    result: Literal["pass", "block", "inconclusive"]
    reasons: list[str]
    notes: list[str]


def load_spec(path: Path = HERE / "spec.json") -> EvalSpec:
    """Step 8.1's spec. Given."""
    return EvalSpec.model_validate_json(path.read_text(encoding="utf-8"))


def load_cases(path: Path = HERE / "cases.jsonl") -> list[Case]:
    """The golden cases. Given."""
    return [Case.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_runs(path: Path = HERE / "runs.json") -> tuple[str, dict[str, dict[str, str]]]:
    """The base commit and every recorded run's results by case: "passed" or "failed". Given."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return str(data["base"]), data["runs"]


def load_quarantine(path: Path = HERE / "quarantine.json") -> list[Entry]:
    """The quarantine list. Given."""
    return [Entry.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))]


def sign_test(regressions: int, fixes: int) -> float:
    """Step 3.2's exact two-sided sign test on the cases that changed. Given."""
    changed = regressions + fixes
    if changed == 0:
        return 1.0
    smaller = min(regressions, fixes)
    return min(1.0, 2 * sum(math.comb(changed, k) for k in range(smaller + 1)) / 2**changed)


def count(number: int, noun: str) -> str:
    """ "1 regression", "2 regressions", "1 fix", "0 fixes". Given."""
    plural = noun + ("es" if noun.endswith("x") else "s")
    return f"{number} {noun if number == 1 else plural}"


def never_cases(cases: Sequence[Case], spec: EvalSpec) -> list[str]:
    """The ids, sorted, of every case that lists a criterion of the spec whose bar is 1: one failure of such a case
    breaks the criterion, so the gate blocks on it whatever the other cases do. Read the bars from the spec, never
    from a list kept by hand: a list kept by hand goes stale when the spec changes."""
    strict = {criterion.id for criterion in spec.criteria if criterion.bar >= 1}
    return sorted(case.id for case in cases if strict & set(case.criteria))


def quarantine_problems(entry: Entry, never: Sequence[str], today: date = TODAY) -> list[str]:
    """Step 3.3's check of one entry, one line per problem, in this order. An empty list means it may set its case
    aside. Given.

    - The case is in `never`: "<id>: serves a criterion that allows no failures, so it cannot be quarantined"
    - No owner, or only spaces: "<id>: no owner. Name who fixes it"
    - No reason, or only spaces: "<id>: no reason"
    - `until` before today: "<id>: expired on <until>. Fix the case, or renew it with a new reason"
    - `until` more than MAX_DAYS after today: "<id>: ends on <until>, more than <MAX_DAYS> days away"
    """
    problems = []
    case = entry.case_id
    if case in never:
        problems.append(f"{case}: serves a criterion that allows no failures, so it cannot be quarantined")
    if not entry.owner.strip():
        problems.append(f"{case}: no owner. Name who fixes it")
    if not entry.reason.strip():
        problems.append(f"{case}: no reason")
    if entry.until < today:
        problems.append(f"{case}: expired on {entry.until.isoformat()}. Fix the case, or renew it with a new reason")
    elif entry.until > today + timedelta(days=MAX_DAYS):
        problems.append(f"{case}: ends on {entry.until.isoformat()}, more than {MAX_DAYS} days away")
    return problems


def gate(
    baseline: dict[str, str],
    candidate: dict[str, str],
    never: Sequence[str],
    entries: Sequence[Entry],
    today: date = TODAY,
    alpha: float = ALPHA,
) -> Decision:
    """The gate's decision on the candidate run against the baseline.

    First the quarantine. For each entry in order: with no quarantine_problems, its case is left out of both runs,
    with the note "<id> quarantined until <until> by <owner>: <reason>"; with problems, the case stays and each
    problem is a note. Then, on what is left, block with every reason that applies, in this order:
    - "results missing for <ids>", the baseline's cases that the candidate has no result for, sorted, joined by ", ";
    - "<id> is not passing, and it serves a criterion that allows no failures", for each case in `never`, sorted,
      that is not "passed" in the candidate, whatever the baseline says and whatever the other cases do.
    Otherwise compare case by case on the cases both runs have: a regression passed on the baseline and not on the
    candidate, a fix the other way round. With r regressions, f fixes and p = sign_test(r, f) to 3 decimal places,
    and the counts written with `count`:
    - r > f and p < alpha: block, "worse: <r regressions> and <f fixes>, p = <p>";
    - r > f otherwise: inconclusive, "<r regressions> and <f fixes> cannot tell a change from chance (p = <p>): a
      person decides, or the set needs more cases";
    - otherwise: pass, "<r regressions> and <f fixes>".
    """
    base, head = dict(baseline), dict(candidate)
    notes = []
    for entry in entries:
        problems = quarantine_problems(entry, never, today)
        if problems:
            notes.extend(problems)
            continue
        base.pop(entry.case_id, None)
        head.pop(entry.case_id, None)
        notes.append(f"{entry.case_id} quarantined until {entry.until.isoformat()} by {entry.owner}: {entry.reason}")
    blocks = []
    missing = sorted(set(base) - set(head))
    if missing:
        blocks.append(f"results missing for {', '.join(missing)}")
    blocks += [
        f"{case} is not passing, and it serves a criterion that allows no failures"
        for case in sorted(never)
        if head.get(case) != "passed"
    ]
    if blocks:
        return Decision(result="block", reasons=blocks, notes=notes)
    shared = sorted(set(base) & set(head))
    r = sum(base[case] == "passed" and head[case] != "passed" for case in shared)
    f = sum(base[case] != "passed" and head[case] == "passed" for case in shared)
    p = sign_test(r, f)
    changes = f"{count(r, 'regression')} and {count(f, 'fix')}"
    if r > f and p < alpha:
        return Decision(result="block", reasons=[f"worse: {changes}, p = {p:.3f}"], notes=notes)
    if r > f:
        reason = (
            f"{changes} cannot tell a change from chance (p = {p:.3f}): a person decides, or the set needs more cases"
        )
        return Decision(result="inconclusive", reasons=[reason], notes=notes)
    return Decision(result="pass", reasons=[changes], notes=notes)


def job_summary(decision: Decision, spec: EvalSpec, base: str, head: str) -> str:
    """The job's step summary, as Markdown:

        ## Quality gate: <result>
        (empty line)
        Commit <head> against <base> on main, for eval spec <spec id> version <version>.
        (empty line)
        - <reason>    (each reason, in order)

    then, when there are notes, an empty line, "### Quarantine", an empty line and "- <note>" for each note. It ends
    with a newline. The result is written in capitals, such as "BLOCK", so it can be read at a glance.
    """
    lines = [
        f"## Quality gate: {decision.result.upper()}",
        "",
        f"Commit {head} against {base} on main, for eval spec {spec.id} version {spec.version}.",
        "",
        *(f"- {reason}" for reason in decision.reasons),
    ]
    if decision.notes:
        lines += ["", "### Quarantine", "", *(f"- {note}" for note in decision.notes)]
    return "\n".join(lines) + "\n"


def exit_code(decision: Decision, override_accepted: bool) -> int:
    """The job's exit status: 0 for a pass, 0 for an inconclusive result when a gate-policy owner's override is
    accepted (step 3.4), and 1 for everything else. A block is never overridden: an override is for a result the
    gate cannot decide, not for one it has decided."""
    if decision.result == "pass":
        return 0
    if decision.result == "inconclusive" and override_accepted:
        return 0
    return 1


if __name__ == "__main__":
    spec, cases = load_spec(), load_cases()
    base, runs = load_runs()
    never, entries = never_cases(cases, spec), load_quarantine()
    status = 0
    for head, run in runs.items():
        if head == base:
            continue
        decision = gate(runs[base], run, never, entries)
        summary = job_summary(decision, spec, base, head)
        print(summary)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
                handle.write(summary)
        status = max(status, exit_code(decision, override_accepted=False))
    sys.exit(status)
