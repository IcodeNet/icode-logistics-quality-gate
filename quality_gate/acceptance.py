"""Step 8.9: acceptance and handover for the acme-logistics AI quality gate.

The capstone ends where Module 7 says an engagement ends: one acceptance run on the agreed commit and set, a report
the customer's owners sign, and a handover note for the customer's team, who will run the gate from now on. The
report says met, not met or not shown for each criterion, with Wilson's interval, as step 7.2 does. The handover
note must agree with the spec in every promise it repeats, or the team inherits a gate that checks something other
than what was signed. Every name, count and commit is invented. Run it with `python -m quality_gate.acceptance`.
"""

import hashlib
import json
import math
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).parent / "data"
Z95 = 1.96
Status = Literal["met", "not met", "not shown"]


class Owners(BaseModel):
    """The two owners of a criterion, or the two signatories. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    customer: str
    supplier: str


class SpecCriterion(BaseModel):
    """A criterion of the spec. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    text: str
    metric: str
    golden_set: str
    bar: float
    slices: list[str]
    owners: Owners


class Judge(BaseModel):
    """The judge's snapshot, rubric and accepted slices. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str
    rubric: str
    accepted_slices: list[str]


class EvalSpec(BaseModel):
    """The gate's eval spec, version 2: step 8.1's version 1 with the judge's slices from step 8.4, approved through
    step 7.3's change control. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    version: int
    customer: str
    system: str
    signatories: Owners
    judge: Judge
    criteria: list[SpecCriterion]


class Counts(BaseModel):
    """A criterion's counts on the acceptance run, from steps 8.3 and 8.4: notes still waiting for a planner are in
    `waiting`. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    passed: int
    measured: int
    missing: int
    schema_failures: int
    waiting: int


class Run(BaseModel):
    """The acceptance run: the spec version and commit both sides agreed, the frozen set, and each criterion's
    counts. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    spec: str
    spec_version: int
    commit: str
    set: str
    set_hash: str
    criteria: dict[str, Counts]


class Result(BaseModel):
    """One criterion's result on the run. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    criterion: str
    status: Status
    sentence: str


class NoteCriterion(BaseModel):
    """A criterion as the handover note repeats it. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    bar: float
    customer_owner: str
    supplier_owner: str
    result: Status


class NoteAlert(BaseModel):
    """An alert of step 8.7 and the person it goes to. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    signal: str
    owner: str


class Handover(BaseModel):
    """The handover note for the customer's team, as structured data, with course 1 step 6.8's runbook and open items.
    Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    system: str
    spec: str
    spec_version: int
    spec_hash: str
    commit: str
    set: str
    criteria: list[NoteCriterion]
    judge: Judge
    alerts: list[NoteAlert]
    runbook: list[str]
    open_items: list[str]


def load_spec(path: Path = HERE / "spec-v2.json") -> EvalSpec:
    """The spec, version 2. Given."""
    return EvalSpec.model_validate_json(path.read_text(encoding="utf-8"))


def load_run(path: Path = HERE / "results.json") -> Run:
    """The acceptance run's counts. Given."""
    return Run.model_validate_json(path.read_text(encoding="utf-8"))


def load_handover(path: Path = HERE / "handover.json") -> Handover:
    """The handover note. Given."""
    return Handover.model_validate_json(path.read_text(encoding="utf-8"))


def spec_hash(spec: EvalSpec) -> str:
    """Step 7.1's spec_hash. Given."""
    canonical = json.dumps(spec.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def wilson(passed: int, cases: int, z: float = Z95) -> tuple[float, float]:
    """Step 1.5's Wilson interval, as (low, high). Given."""
    if cases < 1 or not 0 <= passed <= cases:
        raise ValueError(f"{passed} passed out of {cases} cases is not a result")
    p, n = passed / cases, cases
    denominator = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denominator
    half = z / denominator * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2))
    low = 0.0 if passed == 0 else max(0.0, centre - half)
    high = 1.0 if passed == cases else min(1.0, centre + half)
    return low, high


def percent(value: float) -> str:
    """Step 7.2's percent: a bar with as many decimal places as it needs, and at least one. Given."""
    text = format(Decimal(repr(value)) * 100, "f")
    whole, _, digits = text.partition(".")
    return f"{whole}.{digits.rstrip('0') or '0'}%"


def interval_text(low: float, high: float) -> str:
    """Wilson's interval as text, with its ends rounded outward to one decimal place: the low end down and the high
    end up, so the interval shown is never narrower than the one decided on. A low end of 0.89971 is shown as 89.9%,
    not 90.0%, so a sentence never says that an interval from 90.0% reaches below a bar of 90.0%. Given."""
    return f"{math.floor(low * 1000) / 10:.1f}% to {math.ceil(high * 1000) / 10:.1f}%"


def criterion_result(criterion: SpecCriterion, counts: Counts) -> Result:
    """The criterion's result, as step 7.2 decides it, with notes still waiting for a planner first.

    - `waiting` above 0: "not shown", "not shown: <waiting> notes wait for a planner, so the run has not measured
      every case". A score on the notes marked so far is not a score on the set.
    - A bar of 1: "not met", "not met: <n> outputs failed their own schema, so those cases were never measured, and a
      bar of <bar> allows none" when `schema_failures` is above 0, because an unreadable output may have broken the
      rule; "not met", "not met: no case was measured, and a bar of <bar> is held only by every case passing" when
      `measured` is 0; "met", "met: all <measured> cases passed; a bar of <bar> is held by every case passing" when
      every measured case passed; otherwise "not met", "not met: <failed> of <measured> cases failed, and a bar of
      <bar> allows none".
    - Otherwise, with low and high Wilson's interval on passed of measured, and the rate passed / measured:
      "met" when low is at least the bar, "met: <passed> of <measured> passed (<rate>), and the whole 95% interval,
      <low> to <high>, is at or above the bar of <bar>"; "not met" when high is below it, "not met: <passed> of
      <measured> passed (<rate>), and the whole 95% interval, <low> to <high>, is below the bar of <bar>"; and
      otherwise "not shown", "not shown: <passed> of <measured> passed (<rate>), but the 95% interval, <low> to
      <high>, reaches below the bar of <bar>". With no case measured (every output failed its own schema, say):
      "not shown", "not shown: no case was measured, so nothing shows the bar of <bar> is held".
    Rates have one decimal place, such as 97.9%; the interval is written by `interval_text`, and bars by `percent`.
    Missing outputs are already measured and failed in the counts (step 8.3).
    """
    bar = percent(criterion.bar)
    passed, measured = counts.passed, counts.measured
    if counts.waiting > 0:
        return Result(
            criterion=criterion.id,
            status="not shown",
            sentence=f"not shown: {counts.waiting} notes wait for a planner, so the run has not measured every case",
        )
    if criterion.bar >= 1:
        if counts.schema_failures > 0:
            sentence = (
                f"not met: {counts.schema_failures} outputs failed their own schema, so those cases were never"
                f" measured, and a bar of {bar} allows none"
            )
            return Result(criterion=criterion.id, status="not met", sentence=sentence)
        if measured == 0:
            sentence = f"not met: no case was measured, and a bar of {bar} is held only by every case passing"
            return Result(criterion=criterion.id, status="not met", sentence=sentence)
        if passed == measured:
            sentence = f"met: all {measured} cases passed; a bar of {bar} is held by every case passing"
            return Result(criterion=criterion.id, status="met", sentence=sentence)
        sentence = f"not met: {measured - passed} of {measured} cases failed, and a bar of {bar} allows none"
        return Result(criterion=criterion.id, status="not met", sentence=sentence)
    if measured == 0:
        sentence = f"not shown: no case was measured, so nothing shows the bar of {bar} is held"
        return Result(criterion=criterion.id, status="not shown", sentence=sentence)
    low, high = wilson(passed, measured)
    counted = f"{passed} of {measured} passed ({passed / measured:.1%})"
    interval = interval_text(low, high)
    if low >= criterion.bar:
        sentence = f"met: {counted}, and the whole 95% interval, {interval}, is at or above the bar of {bar}"
        return Result(criterion=criterion.id, status="met", sentence=sentence)
    if high < criterion.bar:
        sentence = f"not met: {counted}, and the whole 95% interval, {interval}, is below the bar of {bar}"
        return Result(criterion=criterion.id, status="not met", sentence=sentence)
    sentence = f"not shown: {counted}, but the 95% interval, {interval}, reaches below the bar of {bar}"
    return Result(criterion=criterion.id, status="not shown", sentence=sentence)


def acceptance_report(spec: EvalSpec, run: Run) -> str:
    """The acceptance report, as Markdown:

        # Acceptance report: <spec.system>
        (empty line)
        Eval spec <spec id> version <version>, SHA-256 <spec_hash>, on commit <commit> and <set>, set hash
        <set_hash> (step 8.2's freeze, by step 1.4's set_hash).
        (empty line)
        - <id>: <sentence>    (one line per criterion, in the spec's order)
        (empty line)
        Overall: every criterion is met.    or    Overall: not accepted: <id> <status>, <id> <status>.
        (empty line)
        ## Sign-off
        (empty line)
        - <customer owner> (<ids joined by ", ">): signed ________ date ________

    one sign-off line per customer owner, in order of first appearance, with the criteria they own. Raise
    ValueError("the run measured <spec> version <n>, not version <version>") when the run's spec or version is not
    the spec's, and ValueError("<id> has no result") for the first criterion of the spec with no counts in the run.
    The report ends with a newline.
    """
    if (run.spec, run.spec_version) != (spec.id, spec.version):
        raise ValueError(f"the run measured {run.spec} version {run.spec_version}, not version {spec.version}")
    results = []
    for criterion in spec.criteria:
        if criterion.id not in run.criteria:
            raise ValueError(f"{criterion.id} has no result")
        results.append(criterion_result(criterion, run.criteria[criterion.id]))
    lines = [
        f"# Acceptance report: {spec.system}",
        "",
        f"Eval spec {spec.id} version {spec.version}, SHA-256 {spec_hash(spec)}, on commit {run.commit} and"
        f" {run.set}, set hash {run.set_hash} (step 8.2's freeze, by step 1.4's set_hash).",
        "",
        *(f"- {result.criterion}: {result.sentence}" for result in results),
        "",
    ]
    open_ = [f"{result.criterion} {result.status}" for result in results if result.status != "met"]
    lines.append("Overall: every criterion is met." if not open_ else f"Overall: not accepted: {', '.join(open_)}.")
    owners: dict[str, list[str]] = {}
    for criterion in spec.criteria:
        owners.setdefault(criterion.owners.customer, []).append(criterion.id)
    lines += ["", "## Sign-off", ""]
    lines += [f"- {name} ({', '.join(ids)}): signed ________ date ________" for name, ids in owners.items()]
    return "\n".join(lines) + "\n"


def handover_problems(note: Handover, spec: EvalSpec, run: Run) -> list[str]:
    """Every way the handover note is out of step with the spec and the run, in this order:

    - "the note names <spec> version <n>, and the spec is <id> version <version>" when the spec or version differs;
      otherwise "the note's SHA-256 is not the spec's" when spec_hash(spec) differs.
    - "the note is for <system>, and the spec for <system>" when the system differs.
    - "the note names commit <c>, and the run is on <commit>", and "the note names <set>, and the run is on <set>".
    - "<id> is in the note twice" for each repeat of a criterion, so a contradictory entry is never skipped.
    - For each criterion of the spec, in order: "<id> is not in the note" when the note does not have it; otherwise
      "<id>: the note gives a bar of <bar>, and the spec <bar>", "<id>: the note names <name> as the customer's
      owner, and the spec <name>", the same for the supplier's owner ("supplier's owner"), and "<id>: the note says
      <result>, and the report <status>", with the report's status from criterion_result, or "<id>: the run has no
      result to compare with the note's" when the run has no counts for it. Bars by `percent`.
    - "<id> is in the note, and not in the spec" for each criterion of the note that the spec does not have.
    - "the note's judge is <model> on <slices>, and the spec's is <model> on <slices>" when the model differs or the
      accepted slices are not the same set of slices (their order does not matter), the slices joined by ", ", or
      "none"; and "the note's judge marks by <rubric>, and the spec's by <rubric>" when the rubric differs.
    - "the <signal> alert goes to <owner>, who is not named in the spec" for each alert whose owner is neither a
      criterion's owner nor a signatory.
    An empty list means the note and the spec agree on everything the note repeats.
    """
    problems = []
    if (note.spec, note.spec_version) != (spec.id, spec.version):
        problems.append(
            f"the note names {note.spec} version {note.spec_version}, and the spec is {spec.id} version {spec.version}"
        )
    elif note.spec_hash != spec_hash(spec):
        problems.append("the note's SHA-256 is not the spec's")
    if note.system != spec.system:
        problems.append(f"the note is for {note.system}, and the spec for {spec.system}")
    if note.commit != run.commit:
        problems.append(f"the note names commit {note.commit}, and the run is on {run.commit}")
    if note.set != run.set:
        problems.append(f"the note names {note.set}, and the run is on {run.set}")
    ids = [item.id for item in note.criteria]
    problems += [f"{cid} is in the note twice" for i, cid in enumerate(ids) if cid in ids[:i]]
    in_note = {item.id: item for item in note.criteria}
    for criterion in spec.criteria:
        repeated = in_note.get(criterion.id)
        if repeated is None:
            problems.append(f"{criterion.id} is not in the note")
            continue
        if repeated.bar != criterion.bar:
            problems.append(
                f"{criterion.id}: the note gives a bar of {percent(repeated.bar)}, and the spec"
                f" {percent(criterion.bar)}"
            )
        if repeated.customer_owner != criterion.owners.customer:
            problems.append(
                f"{criterion.id}: the note names {repeated.customer_owner} as the customer's owner, and the spec"
                f" {criterion.owners.customer}"
            )
        if repeated.supplier_owner != criterion.owners.supplier:
            problems.append(
                f"{criterion.id}: the note names {repeated.supplier_owner} as the supplier's owner, and the spec"
                f" {criterion.owners.supplier}"
            )
        counts = run.criteria.get(criterion.id)
        if counts is None:
            problems.append(f"{criterion.id}: the run has no result to compare with the note's")
        else:
            status = criterion_result(criterion, counts).status
            if repeated.result != status:
                problems.append(f"{criterion.id}: the note says {repeated.result}, and the report {status}")
    known = {criterion.id for criterion in spec.criteria}
    problems += [f"{item.id} is in the note, and not in the spec" for item in note.criteria if item.id not in known]

    def judge(model: str, slices: Sequence[str]) -> str:
        return f"{model} on {', '.join(slices) or 'none'}"

    if note.judge.model != spec.judge.model or set(note.judge.accepted_slices) != set(spec.judge.accepted_slices):
        problems.append(
            f"the note's judge is {judge(note.judge.model, note.judge.accepted_slices)}, and the spec's is"
            f" {judge(spec.judge.model, spec.judge.accepted_slices)}"
        )
    if note.judge.rubric != spec.judge.rubric:
        problems.append(f"the note's judge marks by {note.judge.rubric}, and the spec's by {spec.judge.rubric}")
    people = {spec.signatories.customer, spec.signatories.supplier}
    for criterion in spec.criteria:
        people |= {criterion.owners.customer, criterion.owners.supplier}
    problems += [
        f"the {alert.signal} alert goes to {alert.owner}, who is not named in the spec"
        for alert in note.alerts
        if alert.owner not in people
    ]
    return problems


def handover_markdown(note: Handover) -> str:
    """The handover note as the customer's team reads it. Given."""
    lines = [
        f"# Handover: the AI quality gate for the {note.system}",
        "",
        f"Eval spec {note.spec} version {note.spec_version}, SHA-256 {note.spec_hash}. Acceptance run: commit"
        f" {note.commit} on {note.set}.",
        "",
        "## What the gate promises",
        "",
        "| Criterion | Bar | Customer's owner | Supplier's owner | Result |",
        "|---|---|---|---|---|",
        *(
            f"| {item.id} | {percent(item.bar)} | {item.customer_owner} | {item.supplier_owner} | {item.result} |"
            for item in note.criteria
        ),
        "",
        f"The judge is {note.judge.model}, accepted on {', '.join(note.judge.accepted_slices) or 'no slice'}.",
        "",
        "## Alerts",
        "",
        *(f"- {alert.signal}: {alert.owner}" for alert in note.alerts),
        "",
        "## Runbook",
        "",
        *(f"{number}. {step}" for number, step in enumerate(note.runbook, start=1)),
        "",
        "## Open items",
        "",
        *(f"- {item}" for item in note.open_items),
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    spec, run, note = load_spec(), load_run(), load_handover()
    print(acceptance_report(spec, run))
    print("\n".join(handover_problems(note, spec, run)) or "The handover note agrees with the spec.")
    print()
    print(handover_markdown(note), end="")
