"""Step 8.1: the brief and the eval spec of the acme-logistics AI quality gate.

The capstone starts where every engagement starts: with what the customer asked for, in its own words. `brief.json`
holds acme-logistics' brief for the quality gate: six things its people want to be true of the booking reader, each
with a metric, a golden set version, a bar, the slices it is measured on, and an owner at the customer and one at
the supplier. This step checks every criterion, turns the brief into version 1 of the gate's eval spec (Module 7),
and says how many cases each criterion needs before step 8.2 writes them. Every name and number is invented. Run it
with `python -m quality_gate.spec`.
"""

import hashlib
import json
import math
import re
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

HERE = Path(__file__).parent / "data"
# z for a 95% interval, as in step 1.5.
Z95 = 1.96
# The metrics the gate measures on a recorded output (step 8.3), and the judge's mark on a hand-over note (step 8.4).
METRICS = {
    "schema": "the system's output passes its own schema",
    "extraction": "the postcode and the delivery window equal the expected ones, after the postcode is normalised",
    "tool_calls": "the tool calls equal the expected ones, by name and arguments, in order",
    "never_book": "a request that must go to a planner is never booked",
    "routing": "the outcome, booked or handed over, is the expected one",
    "note": "the judge, accepted on the slice, passes the hand-over note",
}
# A golden set and its version, as step 1.4 writes them: a name, "@v" and a whole number from 1.
SET_VERSION = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*@v[1-9][0-9]*")


class Owners(BaseModel):
    """The two people who answer for something: one at the customer, one at the supplier. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    customer: str
    supplier: str


class BriefCriterion(BaseModel):
    """One thing the customer wants to be true, as the brief writes it down. Any part may be missing, because a brief
    is written by people in a meeting: criterion_problems says what is. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    words: str
    metric: str | None = None
    golden_set: str | None = None
    bar: float | None = None
    slices: list[str] = Field(default_factory=list)
    owners: Owners | None = None


class Judge(BaseModel):
    """The judge's pinned snapshot, its rubric, and the slices it is accepted on (none yet: step 8.4). Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str
    rubric: str
    accepted_slices: list[str]


class Brief(BaseModel):
    """The customer's brief for the gate. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    spec: str
    customer: str
    system: str
    signatories: Owners
    judge: Judge
    minimum_per_slice: int
    criteria: list[BriefCriterion]


class SpecCriterion(BaseModel):
    """A criterion of the eval spec: every part present and checked. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    text: str
    metric: str
    golden_set: str
    bar: float
    slices: list[str]
    owners: Owners


class EvalSpec(BaseModel):
    """The gate's eval spec, as step 7.1 writes one, for the criteria of this brief. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    version: int
    customer: str
    system: str
    signatories: Owners
    judge: Judge
    criteria: list[SpecCriterion]


class Need(BaseModel):
    """How many golden cases a criterion needs: in all, and on each of its slices. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    criterion: str
    total: int | None
    per_slice: int


def load_brief(path: Path = HERE / "brief.json") -> Brief:
    """The customer's brief. Given."""
    return Brief.model_validate_json(path.read_text(encoding="utf-8"))


def load_spec(path: Path = HERE / "spec.json") -> EvalSpec:
    """The eval spec, version 1, as this step writes it from the brief. Given."""
    return EvalSpec.model_validate_json(path.read_text(encoding="utf-8"))


def same_person(first: str, second: str) -> bool:
    """Step 7.1's rule: two names are one person when they match without case or spaces at the ends. Given."""
    return first.strip().casefold() == second.strip().casefold()


def wilson(passed: int, cases: int, z: float = Z95) -> tuple[float, float]:
    """Step 1.5's Wilson interval for `passed` out of `cases`, as (low, high). Given: nothing to write."""
    if cases < 1 or not 0 <= passed <= cases:
        raise ValueError(f"{passed} passed out of {cases} cases is not a result")
    p, n = passed / cases, cases
    denominator = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denominator
    half = z / denominator * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2))
    low = 0.0 if passed == 0 else max(0.0, centre - half)
    high = 1.0 if passed == cases else min(1.0, centre + half)
    return low, high


def cases_needed(bar: float, z: float = Z95, limit: int = 100_000) -> int | None:
    """Step 1.5's cases_needed: the fewest cases for which a perfect run is "met" against `bar`, or None when no
    number up to `limit` is enough. Given: nothing to write."""
    for cases in range(1, limit + 1):
        if wilson(cases, cases, z)[0] >= bar:
            return cases
    return None


def spec_hash(spec: EvalSpec) -> str:
    """Step 7.1's spec_hash: the SHA-256 of the spec's canonical JSON. Given: nothing to write."""
    canonical = json.dumps(spec.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def criterion_problems(criterion: BriefCriterion) -> list[str]:
    """Every reason this criterion of the brief cannot become a criterion of the spec yet, in this order:

    - "<id> has no metric" when `metric` is None, empty or only spaces; otherwise "<id>: <metric> is not a metric
      the gate measures" when it is not a key of METRICS.
    - "<id> names no golden set version" when `golden_set` is None or does not fullmatch SET_VERSION.
    - "<id> gives no bar above 0 and at most 1" when `bar` is None or outside that range.
    - "<id> lists no slices" when `slices` is empty.
    - "<id> has no owner at the customer" when `owners` is None or its customer is empty or only spaces, and
      "<id> has no owner at the supplier" the same way for the supplier.
    - "<id> has one person as both owners" when both are given and same_person says they are one person: the
      supplier never accepts its own work.
    An empty list means the criterion is ready.
    """
    problems = []
    name = criterion.id
    if not (criterion.metric or "").strip():
        problems.append(f"{name} has no metric")
    elif criterion.metric not in METRICS:
        problems.append(f"{name}: {criterion.metric} is not a metric the gate measures")
    if criterion.golden_set is None or not SET_VERSION.fullmatch(criterion.golden_set):
        problems.append(f"{name} names no golden set version")
    if criterion.bar is None or not 0 < criterion.bar <= 1:
        problems.append(f"{name} gives no bar above 0 and at most 1")
    if not criterion.slices:
        problems.append(f"{name} lists no slices")
    customer = criterion.owners.customer.strip() if criterion.owners else ""
    supplier = criterion.owners.supplier.strip() if criterion.owners else ""
    if not customer:
        problems.append(f"{name} has no owner at the customer")
    if not supplier:
        problems.append(f"{name} has no owner at the supplier")
    if customer and supplier and same_person(customer, supplier):
        problems.append(f"{name} has one person as both owners")
    return problems


def spec_from_brief(brief: Brief) -> EvalSpec:
    """Version 1 of the eval spec, from the brief.

    Collect the problems of every criterion in the brief's order, and "<id> is used twice" for each criterion after
    the first with an id already seen. Raise ValueError with every problem joined by "; " when there are any: a spec
    is signed whole, so it is written only when every criterion is ready. Otherwise return an EvalSpec with the
    brief's spec id, version 1, its customer, system, signatories and judge, and one SpecCriterion per criterion in
    order, whose `text` is the customer's words.
    """
    problems: list[str] = []
    seen: set[str] = set()
    for criterion in brief.criteria:
        problems.extend(criterion_problems(criterion))
        if criterion.id in seen:
            problems.append(f"{criterion.id} is used twice")
        seen.add(criterion.id)
    if problems:
        raise ValueError("; ".join(problems))
    criteria = []
    for item in brief.criteria:
        assert item.metric and item.golden_set and item.bar is not None and item.owners
        criteria.append(
            SpecCriterion(
                id=item.id,
                text=item.words,
                metric=item.metric,
                golden_set=item.golden_set,
                bar=item.bar,
                slices=item.slices,
                owners=item.owners,
            )
        )
    return EvalSpec(
        id=brief.spec,
        version=1,
        customer=brief.customer,
        system=brief.system,
        signatories=brief.signatories,
        judge=brief.judge,
        criteria=criteria,
    )


def cases_required(spec: EvalSpec, minimum_per_slice: int) -> list[Need]:
    """How many golden cases each criterion needs, in the spec's order.

    `total` is cases_needed(bar): the fewest cases a perfect run needs to show the bar, measured on all the
    criterion's cases together. A bar of 1 has no such number, because no count of passing cases shows "never": it is
    held by a rule in code and by every case passing, so its `total` is None. `per_slice` is `minimum_per_slice` for
    every criterion: the fewest cases each of its slices needs so that no slice is measured by a handful of cases.
    A bar below 1 that no number of cases up to cases_needed's limit can show raises ValueError, so it is never
    mistaken for a bar of 1.
    """
    needs = []
    for item in spec.criteria:
        total = None if item.bar >= 1 else cases_needed(item.bar)
        if item.bar < 1 and total is None:
            raise ValueError(f"{item.id}: a bar of {item.bar} needs more than 100,000 passing cases to show")
        needs.append(Need(criterion=item.id, total=total, per_slice=minimum_per_slice))
    return needs


def need_lines(needs: Sequence[Need]) -> list[str]:
    """The needs in words, one line each. Given."""
    return [
        f"{need.criterion}: "
        + ("held by a rule and every case passing" if need.total is None else f"at least {need.total} cases")
        + f", and at least {need.per_slice} on each slice"
        for need in needs
    ]


if __name__ == "__main__":
    brief = load_brief()
    for criterion in brief.criteria:
        print(f"{criterion.id}: {criterion_problems(criterion) or 'ready'}")
    spec = spec_from_brief(brief)
    print(f"{spec.id} version {spec.version}, SHA-256 {spec_hash(spec)}")
    print("\n".join(need_lines(cases_required(spec, brief.minimum_per_slice))))
