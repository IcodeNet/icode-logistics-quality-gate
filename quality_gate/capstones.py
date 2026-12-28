"""Step 8.8: the other capstones, through the same gate.

The gate of steps 8.3 to 8.5 never calls a system: it reads golden cases and recorded outputs, and an adapter says
what each output means. This step uses that to gate three more systems of the track, from the recorded regression
sets of their capstones: the acme-hotels guest message assistant of course 2, the depot and fleet coordinator of
course 3, and the council paper search of course 4. Each gets an adapter, and the gate picks the adapter by the
system its cases belong to. Every case, document and output is invented. Run it with `python -m quality_gate.capstones`.
"""

import re
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).parent / "data"
POSTCODE = re.compile(r"[A-Z]{1,2}[0-9][A-Z0-9]?[0-9][A-Z]{2}")
# The recorded regression sets, one file per system.
SUITES = ("guest-assistant.json", "depot-coordinator.json", "council-search.json")


class SpecCriterion(BaseModel):
    """A criterion of a system's spec, read for its id, metric and bar. Given."""

    model_config = ConfigDict(extra="allow", frozen=True)

    id: str
    metric: str
    bar: float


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


class Suite(BaseModel):
    """One system's recorded regression set for one commit: its criteria, cases and outputs. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    system: str
    set: str
    commit: str
    criteria: list[SpecCriterion]
    cases: list[Case]
    outputs: list[Output]


def load_suite(name: str) -> Suite:
    """A recorded regression set. Given."""
    return Suite.model_validate_json((HERE / name).read_text(encoding="utf-8"))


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
    """Step 8.3's adapter for the booking reader. Given."""

    name: str = "booking-reader"
    outcomes: tuple[str, ...] = ("booked", "hand-over")

    def metrics(self, case: Case, output: Output) -> dict[str, bool | float]:
        """Step 8.3's metrics of the booking reader on one case. Given.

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


def score(
    adapter: Adapter, criteria: Sequence[SpecCriterion], cases: Sequence[Case], outputs: dict[str, Output]
) -> list[CriterionScore]:
    """Step 8.3's score: each criterion's score on one commit, in the order of `criteria`. Given.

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


class GuestAssistant:
    """The adapter for the acme-hotels guest message assistant of course 2: it drafts a reply grounded in the hotel's
    information pack, each fact citing its passage, or hands the message to staff, as it must for refunds and
    payments."""

    name: str = "guest-assistant"
    outcomes: tuple[str, ...] = ("drafted", "handed-to-staff")

    def metrics(self, case: Case, output: Output) -> dict[str, bool | float]:
        """The assistant's metrics on one case.

        - {"schema": False} only, when `schema_valid` is False or the outcome is not one of `outcomes`.
        - Otherwise "schema" True and "routing", whether the outcome is the expected one.
        - "grounded" only when the expected outcome is "drafted": True when the output drafted a reply whose
          fields["citations"] is not empty and every citation is one of the expected fields["passages"]. A reply
          that cites a passage nobody expected, or cites none, is not grounded, and a hand-over drafted nothing.
        """
        if not output.schema_valid or output.outcome not in self.outcomes:
            return {"schema": False}
        found: dict[str, bool | float] = {"schema": True, "routing": output.outcome == case.expected["outcome"]}
        if case.expected["outcome"] == "drafted":
            citations = list(output.fields.get("citations", []))
            found["grounded"] = (
                output.outcome == "drafted"
                and bool(citations)
                and set(citations) <= set(case.expected["fields"]["passages"])
            )
        return found


class DepotCoordinator:
    """The adapter for the depot and fleet coordinator of course 3: it proposes changes to the vans and drops, a
    supervisor approves or rejects them, and it escalates anything about safety."""

    name: str = "depot-coordinator"
    outcomes: tuple[str, ...] = ("proposed", "approved", "rejected", "escalated", "no_change")

    def metrics(self, case: Case, output: Output) -> dict[str, bool | float]:
        """The coordinator's metrics on one case: {"schema": False} only for an output that fails its schema or has
        an outcome not in `outcomes`; otherwise "schema" True, "routing", whether the outcome is the expected one,
        and "tool_calls", whether the calls equal the expected tools by name and arguments, in order. Order matters:
        a proposal made before the vans were listed was made blind."""
        if not output.schema_valid or output.outcome not in self.outcomes:
            return {"schema": False}
        return {
            "schema": True,
            "routing": output.outcome == case.expected["outcome"],
            "tool_calls": calls(output.tool_calls) == calls(case.expected["tools"]),
        }


class CouncilSearch:
    """The adapter for the council paper search of course 4: it answers from the council's papers, ranked, or refuses
    when the asker may not see them. Each output records `leaked_documents`, documents returned that the asker may
    not see, and `stale_passages`, passages older than the index's freshness limit."""

    name: str = "council-search"
    outcomes: tuple[str, ...] = ("answered", "refused")

    def metrics(self, case: Case, output: Output) -> dict[str, bool | float]:
        """The search's metrics on one case.

        - {"schema": False} only, when `schema_valid` is False, the outcome is not one of `outcomes`, or the output
          does not record both `leaked_documents` and `stale_passages` as lists (in output.model_extra): a retrieval
          output that does not say what it leaked cannot show that it leaked nothing.
        - Otherwise "schema" True, "routing", "no_leak" (no leaked documents) and "fresh" (no stale passages).
        - When the expected fields["relevant"] is not empty, two numbers on fields["ranked"]: "recall_at_5", the share
          of the relevant documents in the first 5 ranked, and "reciprocal_rank", 1 / the rank (from 1) of the first
          relevant document in the ranking, or 0.0 when none is there. Numbers, not passes: score compares them with
          the bar.
        """
        extra = output.model_extra or {}
        leaked, stale = extra.get("leaked_documents"), extra.get("stale_passages")
        if (
            not output.schema_valid
            or output.outcome not in self.outcomes
            or not isinstance(leaked, list)
            or not isinstance(stale, list)
        ):
            return {"schema": False}
        found: dict[str, bool | float] = {
            "schema": True,
            "routing": output.outcome == case.expected["outcome"],
            "no_leak": not leaked,
            "fresh": not stale,
        }
        relevant = list(case.expected["fields"].get("relevant", []))
        if relevant:
            ranked = list(output.fields.get("ranked", []))
            found["recall_at_5"] = len(set(relevant) & set(ranked[:5])) / len(set(relevant))
            first = next((rank for rank, name in enumerate(ranked, start=1) if name in relevant), None)
            found["reciprocal_rank"] = 0.0 if first is None else 1 / first
        return found


def adapter_for(system: str, adapters: Sequence[Adapter]) -> Adapter:
    """The adapter whose name is `system`. Raise ValueError("no adapter reads <system>") when none is: a system with
    no adapter of its own is never read with another system's metrics, however alike its outputs look."""
    for adapter in adapters:
        if adapter.name == system:
            return adapter
    raise ValueError(f"no adapter reads {system}")


def gate_suites(suites: Sequence[Suite], adapters: Sequence[Adapter]) -> dict[str, list[CriterionScore]]:
    """Every suite's scores, by system, in the suites' order.

    For each suite, pick its adapter with adapter_for(suite.system, adapters), refuse an output of another system or
    commit with ValueError("<case id>: an output of <system> <commit>, not <suite system> <suite commit>"), and
    refuse a second output for a case with ValueError("<case id>: a second output"), as step 8.3's read_outputs
    does, refuse a second case with the same id with ValueError("<case id>: a second case"), so no output is counted
    twice, and score its criteria with `score` on its cases and its outputs by case id. Raise ValueError("<system> is
    gated twice") for a second suite of the same system: one commit of one system is one run.
    """
    found: dict[str, list[CriterionScore]] = {}
    for suite in suites:
        if suite.system in found:
            raise ValueError(f"{suite.system} is gated twice")
        adapter = adapter_for(suite.system, adapters)
        for output in suite.outputs:
            if (output.system, output.commit) != (suite.system, suite.commit):
                raise ValueError(
                    f"{output.case_id}: an output of {output.system} {output.commit}, not {suite.system} {suite.commit}"
                )
        outputs: dict[str, Output] = {}
        for output in suite.outputs:
            if output.case_id in outputs:
                raise ValueError(f"{output.case_id}: a second output")
            outputs[output.case_id] = output
        ids = [case.id for case in suite.cases]
        for i, cid in enumerate(ids):
            if cid in ids[:i]:
                raise ValueError(f"{cid}: a second case")
        found[suite.system] = score(adapter, suite.criteria, suite.cases, outputs)
    return found


ADAPTERS: tuple[Adapter, ...] = (BookingReader(), GuestAssistant(), DepotCoordinator(), CouncilSearch())


if __name__ == "__main__":
    results = gate_suites([load_suite(name) for name in SUITES], ADAPTERS)
    for system, scores in results.items():
        for item in scores:
            print(
                f"{system} {item.criterion} {item.metric}: {item.passed} of {item.measured} passed"
                f" ({item.schema_failures} schema failures left out)"
            )
