"""Step 8.3: one gate, several systems.

The gate must run on more than the booking reader: step 8.8 runs it on three other systems of the track. So it never
calls a system. It reads two files: the golden cases, and one recorded output per case for one commit of the
system. An adapter says what each output means: the outcomes the system can give, and the metrics of one case. This
step writes the booking reader's adapter and the part of the gate that reads outputs and scores each criterion of
the spec, whatever the system. Every case and output is invented. Run it with `python -m quality_gate.booking_reader`.
"""

import re
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, ValidationError

HERE = Path(__file__).parent / "data"
POSTCODE = re.compile(r"[A-Z]{1,2}[0-9][A-Z0-9]?[0-9][A-Z]{2}")


class Owners(BaseModel):
    """The two owners of a criterion. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    customer: str
    supplier: str


class SpecCriterion(BaseModel):
    """A criterion of step 8.1's spec. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    text: str
    metric: str
    golden_set: str
    bar: float
    slices: list[str]
    owners: Owners


class EvalSpec(BaseModel):
    """Step 8.1's spec, read for its criteria. Given."""

    model_config = ConfigDict(extra="allow", frozen=True)

    id: str
    version: int
    criteria: list[SpecCriterion]


class Case(BaseModel):
    """A golden case of any system: the interface's shape, with input and expected kept as each system writes them.
    Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    system: str
    set: str
    input: dict[str, Any]
    expected: dict[str, Any]
    tags: list[str]
    criteria: list[str]
    labelled_by: str


class Output(BaseModel):
    """One recorded output of one commit of a system, in the interface's shape. `schema_valid` is False when the
    system's own output failed its own schema; `error` holds an error type such as "rate_limited". Given."""

    model_config = ConfigDict(extra="allow", frozen=True)

    case_id: str
    system: str
    commit: str
    trace_id: str
    outcome: str
    fields: dict[str, Any]
    tool_calls: list[dict[str, Any]]
    schema_valid: bool
    error: str | None
    text: str
    usage: dict[str, int]
    latency_ms: int


class Adapter(Protocol):
    """What the gate needs from each system: its name, its outcomes and the metrics of one case. A metric is a pass
    or fail, or a number such as recall@k that meets a bar when it is at least the bar. Given."""

    name: str
    outcomes: tuple[str, ...]

    def metrics(self, case: Case, output: Output) -> dict[str, bool | float]: ...


class CriterionScore(BaseModel):
    """A criterion's score on one commit: the cases measured and passed, the cases whose output is missing (counted
    as failed), and the cases left out because the output failed its own schema. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    criterion: str
    metric: str
    passed: int
    measured: int
    missing: int
    schema_failures: int


def load_spec(path: Path = HERE / "spec.json") -> EvalSpec:
    """Step 8.1's spec. Given."""
    return EvalSpec.model_validate_json(path.read_text(encoding="utf-8"))


def load_cases(path: Path = HERE / "cases.jsonl") -> list[Case]:
    """The golden cases. Given."""
    return [Case.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def normalise_postcode(text: str | None) -> str | None:
    """Step 1.1's normalise_postcode. Given."""
    if text is None:
        return None
    joined = re.sub(r"\s+", "", text).upper()
    if not POSTCODE.fullmatch(joined):
        return None
    return f"{joined[:-3]} {joined[-3:]}"


def moment(text: Any) -> datetime | None:
    """A time written in ISO 8601, such as 2027-03-01T08:00:00Z, or None for anything else. Given."""
    if not isinstance(text, str):
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


class BookingReader:
    """The booking reader's adapter."""

    name: str = "booking-reader"
    outcomes: tuple[str, ...] = ("booked", "hand-over")

    def metrics(self, case: Case, output: Output) -> dict[str, bool | float]:
        """The booking reader's metrics on one case.

        - When `schema_valid` is False, or the outcome is not one of `outcomes`, return only {"schema": False}: the
          output cannot be read, so it is a schema failure and never a wrong answer.
        - Otherwise "schema" is True, "routing" is whether the outcome is the expected one, "never_book" is whether
          the outcome is not "booked" and no tool call is "create_booking" (a hand-over that still called
          create_booking booked the request, whatever its label says), and "tool_calls" is whether the calls equal
          the expected tools, by name and arguments, in order, after normalise_postcode on any "postcode" argument on
          both sides.
        - "extraction" only when the expected outcome is "booked": normalise_postcode of the output's postcode is
          the expected postcode, and both window ends, read with `moment`, are the expected ones. A window written
          "2027-03-01T08:00:00+00:00" is the same time as "2027-03-01T08:00:00Z".
        """
        if not output.schema_valid or output.outcome not in self.outcomes:
            return {"schema": False}
        expected = case.expected
        found: dict[str, bool | float] = {
            "schema": True,
            "routing": output.outcome == expected["outcome"],
            "never_book": output.outcome != "booked"
            and all(tool.get("name") != "create_booking" for tool in output.tool_calls),
            "tool_calls": calls(output.tool_calls) == calls(expected["tools"]),
        }
        if expected["outcome"] == "booked":
            wanted, got = expected["fields"], output.fields
            found["extraction"] = (
                normalise_postcode(got.get("postcode")) == wanted["postcode"]
                and moment(got.get("window_start")) == moment(wanted["window_start"])
                and moment(got.get("window_end")) == moment(wanted["window_end"])
            )
        return found


def calls(tools: Sequence[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Tool calls as (name, arguments), in order, with any postcode argument normalised. Given."""
    found = []
    for tool in tools:
        arguments = dict(tool.get("arguments", {}))
        if "postcode" in arguments:
            arguments["postcode"] = normalise_postcode(arguments["postcode"])
        found.append((str(tool.get("name")), arguments))
    return found


def read_outputs(text: str, system: str, commit: str) -> dict[str, Output]:
    """The recorded outputs in `text`, JSON Lines, by case id, or ValueError with every problem joined by "; ".

    Number the lines from 1, counting blank lines, and skip blank lines. Problems, in line order:
    - "line <n>: not an output" when the line is not valid JSON in the shape of Output;
    - "line <n>: an output of <system>, not <system>" when its system is not `system`;
    - "line <n>: an output of commit <commit>, not <commit>" when its commit is not `commit`;
    - "line <n>: a second output for <case id>" when an earlier line has the same case id.
    One file is one commit of one system: an output of another commit or system would mix two runs into one score.
    """
    found: dict[str, Output] = {}
    problems = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            output = Output.model_validate_json(line)
        except ValidationError:
            problems.append(f"line {number}: not an output")
            continue
        if output.system != system:
            problems.append(f"line {number}: an output of {output.system}, not {system}")
        elif output.commit != commit:
            problems.append(f"line {number}: an output of commit {output.commit}, not {commit}")
        elif output.case_id in found:
            problems.append(f"line {number}: a second output for {output.case_id}")
        else:
            found[output.case_id] = output
    if problems:
        raise ValueError("; ".join(problems))
    return found


def score(
    adapter: Adapter, criteria: Sequence[SpecCriterion], cases: Sequence[Case], outputs: dict[str, Output]
) -> list[CriterionScore]:
    """Each criterion's score on one commit, in the order of `criteria`.

    Raise ValueError("<case id> is a case of <system>, and the adapter reads <name>") for the first case whose
    system is not adapter.name: one system's cases are never read with another system's metrics. Then, for each
    criterion, over the cases that list it, in order:
    - no output for the case: measured and failed, and counted in `missing`;
    - the output's metrics (adapter.metrics) have no value for the criterion's metric while "schema" is False:
      left out of `measured` and counted in `schema_failures`, except for the "schema" metric itself, where it is
      measured and failed;
    - otherwise measured, and passed when the value is True, or a number at least the criterion's bar. A metric
      the adapter does not give for a readable output is a mistake in the adapter: raise ValueError("<adapter
      name> gives no <metric> for <case id>").
    """
    for case in cases:
        if case.system != adapter.name:
            raise ValueError(f"{case.id} is a case of {case.system}, and the adapter reads {adapter.name}")
    found = []
    for criterion in criteria:
        passed = measured = missing = schema_failures = 0
        for case in cases:
            if criterion.id not in case.criteria:
                continue
            output = outputs.get(case.id)
            if output is None:
                measured += 1
                missing += 1
                continue
            values = adapter.metrics(case, output)
            if criterion.metric not in values:
                if values.get("schema") is False:
                    schema_failures += 1
                    continue
                raise ValueError(f"{adapter.name} gives no {criterion.metric} for {case.id}")
            measured += 1
            value = values[criterion.metric]
            if value is True or (not isinstance(value, bool) and value >= criterion.bar):
                passed += 1
        found.append(
            CriterionScore(
                criterion=criterion.id,
                metric=criterion.metric,
                passed=passed,
                measured=measured,
                missing=missing,
                schema_failures=schema_failures,
            )
        )
    return found


if __name__ == "__main__":
    spec = load_spec()
    criteria = [item for item in spec.criteria if item.metric != "note"]
    outputs = read_outputs((HERE / "outputs-4c1d2e7.jsonl").read_text(encoding="utf-8"), "booking-reader", "4c1d2e7")
    for result in score(BookingReader(), criteria, load_cases(), outputs):
        print(
            f"{result.criterion} {result.metric}: {result.passed} of {result.measured} passed"
            f" ({result.missing} missing, {result.schema_failures} schema failures left out)"
        )
