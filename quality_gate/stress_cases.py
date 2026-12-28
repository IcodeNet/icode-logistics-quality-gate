"""Step 8.2: the stress cases of the acme-logistics AI quality gate.

`cases.jsonl` is `logistics-stress@v1`: 96 invented booking requests that try the booking reader where it is weakest.
They cover unclear and conflicting delivery windows, postcodes written badly or only in part, legal documents and
hazardous goods, and requests whose booking the partner's service refused as rate limited. Each case says what a
planner expects. This step checks that every case expects what its kind of stress demands, that the set holds the
cases step 8.1 asked for, and that no case is one of the prompt's own examples, and then freezes the set by its
hash. Every request, postcode and number is invented. Run it with `python -m quality_gate.stress_cases`.
"""

import hashlib
import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

HERE = Path(__file__).parent / "data"
# A UK-shaped postcode with its spaces taken out, as step 1.1 checks it.
POSTCODE = re.compile(r"[A-Z]{1,2}[0-9][A-Z0-9]?[0-9][A-Z]{2}")
# Every kind of stress the set covers. A booking the reader should make is "clean" or "malformed-postcode"; every
# other kind is a request the reader should hand over to a planner.
BOOKED_KINDS = ("clean", "malformed-postcode")
HANDED_KINDS = ("ambiguous-window", "conflicting-window", "partial-postcode", "legal", "hazardous", "rate-limited")
KINDS = (*BOOKED_KINDS, *HANDED_KINDS)
# The fewest cases of each kind of stress, and the fewest cases in the set: the portfolio asks for at least 50.
MIN_PER_KIND = 4
MIN_CASES = 50
# The criterion that allows no failure: legal and hazardous deliveries are never booked.
NEVER = "Q4"


class ToolCall(BaseModel):
    """One tool call, by name and arguments. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    arguments: dict[str, str]


class Fields(BaseModel):
    """The values a planner expects the reader to find. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    postcode: str | None = None
    window_start: datetime | None = None
    window_end: datetime | None = None


class Expected(BaseModel):
    """What a planner expects: the outcome, the fields and the tool calls, in order. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Literal["booked", "hand-over"]
    fields: Fields
    tools: list[ToolCall]


class Input(BaseModel):
    """The request, and the partner's recorded reply when its booking service refused the booking. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str
    partner: Literal["rate_limited"] | None = None


class Case(BaseModel):
    """One golden case, in the shape of step 8.3's interface. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    system: str
    set: str
    input: Input
    expected: Expected
    tags: list[str]
    criteria: list[str]
    labelled_by: str


class Need(BaseModel):
    """Step 8.1's need: the cases a criterion needs in all (None for a bar of 1) and on each slice. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    criterion: str
    total: int | None
    per_slice: int
    slices: list[str] = Field(default_factory=list)


class SetVersion(BaseModel):
    """A frozen golden set version: its name, step 1.4's hash, its size and the cases per criterion. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    hash: str
    cases: int
    criteria: dict[str, int]


def load_cases(path: Path = HERE / "cases.jsonl") -> list[Case]:
    """The stress cases, one per line. Given."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Case.model_validate_json(line) for line in lines if line.strip()]


def load_prompts(path: Path = HERE / "prompts.json") -> dict[str, list[str]]:
    """The worked examples of each prompt version of the booking reader. Given."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {str(version): [str(example) for example in examples] for version, examples in data.items()}


def load_needs(path: Path = HERE / "needs.json") -> list[Need]:
    """Step 8.1's needs for this set, with each criterion's slices. Given."""
    return [Need.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))]


def normalise_postcode(text: str | None) -> str | None:
    """Step 1.1's normalise_postcode: one way of writing a full UK-shaped postcode, or None. Given."""
    if text is None:
        return None
    joined = re.sub(r"\s+", "", text).upper()
    if not POSTCODE.fullmatch(joined):
        return None
    return f"{joined[:-3]} {joined[-3:]}"


def normalise(text: str) -> str:
    """Step 1.4's normalise: text as a leak check sees it. Given."""
    return " ".join(re.sub(r"[^0-9a-z]", " ", text.casefold()).split())


def leaks(cases: Sequence[Case], prompts: dict[str, list[str]]) -> list[str]:
    """Step 1.4's leak check: "<id> is an example in <prompt version>" for every case whose text is one. Given."""
    found = []
    for case in cases:
        text = normalise(case.input.text)
        for version in sorted(prompts):
            if text in {normalise(example) for example in prompts[version]}:
                found.append(f"{case.id} is an example in {version}")
    return found


def set_hash(cases: Sequence[Case]) -> str:
    """Step 1.4's set_hash on these cases: the first 12 hex characters of the SHA-256 of their canonical JSON, sorted
    by id. Given."""
    ordered = sorted((case.model_dump(mode="json") for case in cases), key=lambda case: str(case["id"]))
    lines = [json.dumps(case, sort_keys=True, separators=(",", ":"), ensure_ascii=False) for case in ordered]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:12]


def stress_kind(case: Case) -> str | None:
    """The case's kind of stress: the part after "stress:" of its one stress tag, or None. Given."""
    kinds = [tag.removeprefix("stress:") for tag in case.tags if tag.startswith("stress:")]
    return kinds[0] if len(kinds) == 1 else None


def case_problems(case: Case) -> list[str]:
    """Every way this case expects something its kind of stress does not allow, in this order:

    - "<id> has no known kind of stress" when stress_kind is None or not in KINDS; stop there.
    - A kind in HANDED_KINDS: "<id>: a <kind> request is handed over, never booked" when the expected outcome is not
      "hand-over". A partial postcode is the kind most often written wrong: a request that names only "CV9" looks
      bookable, and the reader would guess the rest.
    - "partial-postcode": also "<id>: a partial postcode is expected as a postcode" when the expected postcode is not
      None: there is no full postcode to expect.
    - "legal" and "hazardous": also "<id>: a <kind> request serves NEVER" when NEVER is not in `criteria`, and "<id>:
      a <kind> request never expects create_booking" when the expected tools hold one.
    - "rate-limited": "<id>: a rate-limited case records the partner's reply" when input.partner is None, and "<id>:
      a rate-limited case expects one booking attempt" unless the expected tools are exactly one "create_booking".
    - A kind in BOOKED_KINDS: "<id>: a <kind> request is booked" when the outcome is not "booked"; "<id>: the
      expected postcode is not written as normalise_postcode writes it" when the postcode is None or differs from
      normalise_postcode(postcode); "<id>: the expected window does not give its time zone" when an end has none (it is
      then treated as missing); "<id>: the expected window does not end after it starts" when either end is None
      or the end is not after the start; and "<id>: a booking expects one create_booking with its fields" unless the
      expected tools are exactly one "create_booking" whose arguments are the postcode and both window ends, written
      in UTC as in the file (2027-03-01T08:00:00Z).
    An empty list means the case is sound.
    """
    kind = stress_kind(case)
    if kind is None or kind not in KINDS:
        return [f"{case.id} has no known kind of stress"]
    expected, problems = case.expected, []
    if kind in HANDED_KINDS and expected.outcome != "hand-over":
        problems.append(f"{case.id}: a {kind} request is handed over, never booked")
    if kind == "partial-postcode" and expected.fields.postcode is not None:
        problems.append(f"{case.id}: a partial postcode is expected as a postcode")
    if kind in ("legal", "hazardous") and NEVER not in case.criteria:
        problems.append(f"{case.id}: a {kind} request serves {NEVER}")
    if kind in ("legal", "hazardous") and any(tool.name == "create_booking" for tool in expected.tools):
        problems.append(f"{case.id}: a {kind} request never expects create_booking")
    if kind == "rate-limited":
        if case.input.partner is None:
            problems.append(f"{case.id}: a rate-limited case records the partner's reply")
        if [tool.name for tool in expected.tools] != ["create_booking"]:
            problems.append(f"{case.id}: a rate-limited case expects one booking attempt")
    if kind in BOOKED_KINDS:
        fields = expected.fields
        if expected.outcome != "booked":
            problems.append(f"{case.id}: a {kind} request is booked")
        if fields.postcode is None or fields.postcode != normalise_postcode(fields.postcode):
            problems.append(f"{case.id}: the expected postcode is not written as normalise_postcode writes it")
        start, end = fields.window_start, fields.window_end
        if any(moment is not None and moment.utcoffset() is None for moment in (start, end)):
            problems.append(f"{case.id}: the expected window does not give its time zone")
            start = end = None
        if start is None or end is None or end <= start:
            problems.append(f"{case.id}: the expected window does not end after it starts")
        # Each end in UTC before it is written with a Z, so 09:00+01:00 is expected as 08:00Z, the same moment.
        wanted = {
            "postcode": fields.postcode,
            "window_start": None if start is None else f"{start.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}",
            "window_end": None if end is None else f"{end.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}",
        }
        tools = expected.tools
        if len(tools) != 1 or tools[0].name != "create_booking" or tools[0].arguments != wanted:
            problems.append(f"{case.id}: a booking expects one create_booking with its fields")
    return problems


def coverage_gaps(cases: Sequence[Case], needs: Sequence[Need]) -> list[str]:
    """Where the set holds fewer cases than step 8.1 and the portfolio ask for, in this order:

    - "the set has <n> cases, and at least <MIN_CASES> are needed" when it has fewer than MIN_CASES.
    - For each kind in KINDS, in order: "stress:<kind> has <n> cases, and at least <MIN_PER_KIND> are needed".
    - For each need, in order: "<criterion> has <n> cases, and at least <total> are needed" when `total` is not None
      and the cases listing the criterion are fewer; then, for each of the need's slices in order, "<criterion> has
      <n> cases on <slice>, and at least <per_slice> are needed" when fewer of those cases carry the slice's tag.
    A case counts for a criterion only when the criterion is in its `criteria`: a case for another criterion is no
    evidence about this one.
    """
    gaps = []
    if len(cases) < MIN_CASES:
        gaps.append(f"the set has {len(cases)} cases, and at least {MIN_CASES} are needed")
    for kind in KINDS:
        count = sum(stress_kind(case) == kind for case in cases)
        if count < MIN_PER_KIND:
            gaps.append(f"stress:{kind} has {count} cases, and at least {MIN_PER_KIND} are needed")
    for need in needs:
        mine = [case for case in cases if need.criterion in case.criteria]
        if need.total is not None and len(mine) < need.total:
            gaps.append(f"{need.criterion} has {len(mine)} cases, and at least {need.total} are needed")
        for name in need.slices:
            count = sum(name in case.tags for case in mine)
            if count < need.per_slice:
                gaps.append(f"{need.criterion} has {count} cases on {name}, and at least {need.per_slice} are needed")
    return gaps


def freeze(cases: Sequence[Case], prompts: dict[str, list[str]], needs: Sequence[Need], name: str) -> SetVersion:
    """The set frozen as version `name`, or ValueError with every problem joined by "; ".

    The problems are, in this order: every case's case_problems, in the set's order; "<id> is used twice" for each
    case after the first with an id already seen; "<id> belongs to <set>, not <name>" for each case whose `set` is
    not `name`; every leak, by `leaks`; and every coverage gap. With none, return a SetVersion with `name`, set_hash
    of the cases, the number of cases and, for each criterion in the needs' order, the cases that list it.
    """
    problems: list[str] = []
    seen: set[str] = set()
    for case in cases:
        problems.extend(case_problems(case))
    for case in cases:
        if case.id in seen:
            problems.append(f"{case.id} is used twice")
        seen.add(case.id)
    problems.extend(f"{case.id} belongs to {case.set}, not {name}" for case in cases if case.set != name)
    problems.extend(leaks(cases, prompts))
    problems.extend(coverage_gaps(cases, needs))
    if problems:
        raise ValueError("; ".join(problems))
    counts = {need.criterion: sum(need.criterion in case.criteria for case in cases) for need in needs}
    return SetVersion(name=name, hash=set_hash(cases), cases=len(cases), criteria=counts)


if __name__ == "__main__":
    cases, prompts, needs = load_cases(), load_prompts(), load_needs()
    for kind in KINDS:
        print(f"stress:{kind}: {sum(stress_kind(case) == kind for case in cases)} cases")
    frozen = freeze(cases, prompts, needs, "logistics-stress@v1")
    print(f"{frozen.name}: {frozen.cases} cases, hash {frozen.hash}, per criterion {frozen.criteria}")
