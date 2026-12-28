"""Step 8.7: drift, cost and the dashboard data of the acme-logistics AI quality gate.

The live scores of step 8.6 pile up every day. This step reads one week of them, as Module 6 does: whether the mix of
requests has moved from last month, which slices pass less often than their agreed baseline, and whether the model
calls are spending the budget too fast. Each alert names its owner. It writes the result as one JSON document, the
data a dashboard reads, so that any front end, or none, shows the same numbers. Every count and cost is invented.
Run it with `python -m quality_gate.monitoring`.
"""

import json
import math
import sys
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).parent / "data"
Z95 = 1.96
# Step 6.1's floor for a share of 0, and its rules of thumb for the index.
FLOOR = 0.0001
LITTLE = 0.10
SIGNIFICANT = 0.25
# The fewest requests a week needs before its mix is compared (step 6.1).
MIN_REQUESTS = 1000
# Each slice's baseline: the share of requests passing every check in the four weeks after go-live, agreed with the
# planners (step 6.2). Invented. The phone channel is new this week, so it has none until the planners agree one.
BASELINES = {"channel:email": 0.97, "channel:portal": 0.96, "channel:whatsapp": 0.93}
# The fewest scored requests a slice needs in the week before it can be called worse (step 6.2).
MIN_SCORED = 100
# The model calls' budget, in course 2's invented credits, for 30 days, agreed with the budget owner.
BUDGET = Decimal("120")
PERIOD_DAYS = 30
# Step 6.4's idea on daily totals: the cost alert fires when the budget is being spent at least this many times as
# fast as it lasts, over the last 7 days and over the last day both, so one busy day alone does not fire it.
BURN = 1.5
# Who each kind of alert goes to, from the spec's owners.
OWNERS = {
    "mix": "Evals engineer, quality gate team",
    "quality": "Planning desk lead, acme-logistics",
    "cost": "Engagement lead, quality gate team",
}

SliceStatus = Literal["normal", "worse", "too few to tell", "no baseline"]


class Day(BaseModel):
    """What the model calls cost on one day, in credits. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    day: date
    cost: Decimal


class Monitoring(BaseModel):
    """One week of live data: the Monday it starts, the mix of last month and of the week, each slice's passed and
    scored requests in the week, and 28 days of cost. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    week: date
    reference: dict[str, int]
    mix: dict[str, int]
    scores: dict[str, tuple[int, int]]
    costs: list[Day]


class Mix(BaseModel):
    """The week's mix against last month's. `psi` and `level` are None in a week too quiet to compare. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    requests: int
    psi: float | None
    level: str | None
    new_slices: list[str]


class SliceRow(BaseModel):
    """One slice's week: its counts, rate and Wilson interval, its baseline and its status. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    slice: str
    passed: int
    scored: int
    rate: float
    low: float
    high: float
    baseline: float | None
    status: SliceStatus


class Cost(BaseModel):
    """The cost against the budget: the last 7 days' spend and the two burn rates. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    spent_7d: Decimal
    budget_per_day: Decimal
    burn_7d: float
    burn_1d: float
    alert: bool


class Alert(BaseModel):
    """One alert on the dashboard, with its owner. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    signal: Literal["mix", "quality", "cost"]
    subject: str
    owner: str
    text: str


class Dashboard(BaseModel):
    """The document a dashboard reads. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    spec: str
    spec_version: int
    week: date
    mix: Mix
    slices: list[SliceRow]
    cost: Cost
    alerts: list[Alert]


def load_monitoring(path: Path = HERE / "monitoring.json") -> Monitoring:
    """The recorded week. Given."""
    return Monitoring.model_validate_json(path.read_text(encoding="utf-8"))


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


def psi(reference: Mapping[str, int], week: Mapping[str, int]) -> float:
    """Step 6.1's population stability index of the week's mix against the reference, with FLOOR for a share of 0.
    Given."""
    names = list(dict.fromkeys([*reference, *week]))
    ref_total, week_total = sum(reference.values()), sum(week.values())
    total = 0.0
    for name in names:
        e = max(reference.get(name, 0) / ref_total, FLOOR)
        a = max(week.get(name, 0) / week_total, FLOOR)
        total += (a - e) * math.log(a / e)
    return total


def mix_status(reference: Mapping[str, int], week: Mapping[str, int], minimum: int = MIN_REQUESTS) -> Mix:
    """How far the week's mix has moved from the reference.

    `requests` is the week's total, and `new_slices` the week's slices that the reference does not have or has 0
    of, in the week's order. With fewer than `minimum` requests, `psi` and `level` are None: a quiet week's shares
    move by chance. Otherwise `psi` is the index rounded to 4 decimal places, and `level` is step 6.1's rule of
    thumb on the unrounded index: "little shift" below LITTLE, "significant shift" above SIGNIFICANT, and "moderate
    shift" from LITTLE to SIGNIFICANT, both ends included.
    """
    requests = sum(week.values())
    new = [name for name, count in week.items() if count > 0 and reference.get(name, 0) == 0]
    if requests < minimum:
        return Mix(requests=requests, psi=None, level=None, new_slices=new)
    index = psi(reference, week)
    level = "little shift" if index < LITTLE else "significant shift" if index > SIGNIFICANT else "moderate shift"
    return Mix(requests=requests, psi=round(index, 4), level=level, new_slices=new)


def slice_status(name: str, passed: int, scored: int, minimum: int = MIN_SCORED) -> SliceRow:
    """One slice's week against its baseline in BASELINES, as step 6.2 decides it.

    The rate is passed / scored, and low and high are Wilson's interval. The status is:
    - "no baseline" when the slice has none in BASELINES, with `baseline` None;
    - "too few to tell" when `scored` is below `minimum`, whatever the interval says: a few requests are often one
      customer's template sent a few times, and an alert on them sends a person after noise;
    - "worse" when the whole interval is below the baseline: its upper end, `high`, is below it;
    - "normal" otherwise.
    Raise ValueError("<slice> has no scored requests") when `scored` is 0.
    """
    if scored == 0:
        raise ValueError(f"{name} has no scored requests")
    low, high = wilson(passed, scored)
    baseline = BASELINES.get(name)
    status: SliceStatus
    if baseline is None:
        status = "no baseline"
    elif scored < minimum:
        status = "too few to tell"
    elif high < baseline:
        status = "worse"
    else:
        status = "normal"
    return SliceRow(
        slice=name,
        passed=passed,
        scored=scored,
        rate=passed / scored,
        low=low,
        high=high,
        baseline=baseline,
        status=status,
    )


def cost_status(days: Sequence[Day], budget: Decimal = BUDGET, period_days: int = PERIOD_DAYS) -> Cost:
    """The cost against the budget, from the days in date order.

    The budget per day is budget / period_days. `spent_7d` is the sum of the last 7 days. `burn_7d` is the last 7
    days' average spend per day divided by the budget per day, and `burn_1d` the last day's spend divided by it, each
    as a float rounded to 3 decimal places: a burn rate of 1 spends the budget exactly over its period. `alert` is
    True when both exact rates, before rounding, are at least BURN: a rate of 1.4996 is shown as 1.5 and does not
    fire. Raise ValueError("cost needs 7 days, and there are <n>") with fewer than 7.
    """
    if len(days) < 7:
        raise ValueError(f"cost needs 7 days, and there are {len(days)}")
    per_day = budget / period_days
    last = list(days)[-7:]
    spent = sum((day.cost for day in last), Decimal(0))
    exact_7d, exact_1d = spent / 7 / per_day, last[-1].cost / per_day
    threshold = Decimal(str(BURN))
    return Cost(
        spent_7d=spent,
        budget_per_day=per_day,
        burn_7d=round(float(exact_7d), 3),
        burn_1d=round(float(exact_1d), 3),
        alert=exact_7d >= threshold and exact_1d >= threshold,
    )


def dashboard(data: Monitoring, spec: str, spec_version: int) -> Dashboard:
    """The dashboard's document for the week.

    `mix` is mix_status of the reference and the week's mix; `slices` is slice_status of every slice in
    `data.scores`, in its order; `cost` is cost_status of the costs. `alerts`, in this order, each with its owner from
    OWNERS:
    - "mix", subject "mix", when the level is "significant shift": "the mix of requests has moved from last month
      (PSI <psi>)", the index to 4 decimal places;
    - "mix", subject the slice, for each new slice: "<slice> is new this week, and the golden set has no cases for it";
    - "quality", subject the slice, for each slice whose status is "worse": "<slice> passes <rate> of <scored>
      requests, below its baseline of <baseline>", rates as percentages with one decimal place and counts with
      commas, such as 1,500;
    - "cost", subject "cost", when the cost alert fires: "the model calls are spending the budget <burn_7d> times as
      fast as it lasts over 7 days, and <burn_1d> times over the last day", each to 2 decimal places.
    A slice that is "too few to tell" or has "no baseline" is shown on the dashboard and never alerts.
    """
    mix = mix_status(data.reference, data.mix)
    slices = [slice_status(name, passed, scored) for name, (passed, scored) in data.scores.items()]
    cost = cost_status(data.costs)
    alerts = []
    if mix.level == "significant shift":
        alerts.append(
            Alert(
                signal="mix",
                subject="mix",
                owner=OWNERS["mix"],
                text=f"the mix of requests has moved from last month (PSI {mix.psi:.4f})",
            )
        )
    alerts += [
        Alert(
            signal="mix",
            subject=name,
            owner=OWNERS["mix"],
            text=f"{name} is new this week, and the golden set has no cases for it",
        )
        for name in mix.new_slices
    ]
    alerts += [
        Alert(
            signal="quality",
            subject=row.slice,
            owner=OWNERS["quality"],
            text=f"{row.slice} passes {row.rate:.1%} of {row.scored:,} requests, below its baseline of"
            f" {row.baseline:.1%}",
        )
        for row in slices
        if row.status == "worse" and row.baseline is not None
    ]
    if cost.alert:
        alerts.append(
            Alert(
                signal="cost",
                subject="cost",
                owner=OWNERS["cost"],
                text=f"the model calls are spending the budget {cost.burn_7d:.2f} times as fast as it lasts over 7"
                f" days, and {cost.burn_1d:.2f} times over the last day",
            )
        )
    return Dashboard(
        spec=spec, spec_version=spec_version, week=data.week, mix=mix, slices=slices, cost=cost, alerts=alerts
    )


def dashboard_json(board: Dashboard) -> str:
    """The document as JSON, keys sorted and indented, decimals as strings, ending with a newline. Given."""
    return json.dumps(board.model_dump(mode="json"), sort_keys=True, indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    # Standard output holds only the JSON document, for a dashboard to read; the alerts, for a person, go to
    # standard error.
    board = dashboard(load_monitoring(), "quality-gate-spec", 1)
    print(dashboard_json(board), end="")
    for alert in board.alerts:
        print(f"{alert.signal:8} {alert.owner}: {alert.text}", file=sys.stderr)
