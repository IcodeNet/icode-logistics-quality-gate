"""Tests for step 8.7. One recorded week of live data is a file in quality_gate/data: nothing is measured live."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest

from quality_gate.monitoring import (
    Dashboard,
    Day,
    cost_status,
    dashboard,
    dashboard_json,
    load_monitoring,
    mix_status,
    slice_status,
)

DATA = load_monitoring()


def days(*costs):
    return [Day(day=date(2027, 3, 1) + timedelta(days=number), cost=Decimal(cost)) for number, cost in enumerate(costs)]


# mix_status


def test_the_weeks_mix_has_moved_a_little_and_the_phone_channel_is_new():
    mix = mix_status(DATA.reference, DATA.mix)
    assert (mix.requests, mix.psi, mix.level, mix.new_slices) == (4560, 0.0869, "little shift", ["channel:phone"])


def test_a_quiet_week_has_no_index_but_still_names_a_new_slice():
    mix = mix_status(DATA.reference, {"channel:email": 500, "channel:phone": 20})
    assert (mix.psi, mix.level, mix.new_slices) == (None, None, ["channel:phone"])
    assert mix_status(DATA.reference, {"channel:email": 998, "channel:portal": 1}).psi is None
    assert mix_status(DATA.reference, {"channel:email": 1000}).level == "significant shift"


def test_a_slice_with_no_requests_last_month_is_new():
    mix = mix_status({**DATA.reference, "channel:phone": 0}, DATA.mix)
    assert mix.new_slices == ["channel:phone"]


# slice_status


def test_a_slice_is_worse_only_when_its_whole_interval_is_below_its_baseline():
    rows = [slice_status(name, passed, scored) for name, (passed, scored) in DATA.scores.items()]
    assert [(row.slice, row.status) for row in rows] == [
        ("channel:email", "normal"),
        ("channel:portal", "normal"),
        ("channel:whatsapp", "worse"),
        ("channel:phone", "no baseline"),
    ]
    assert rows[2].high < 0.93 and rows[1].low < 0.96 <= rows[1].high


def test_no_slice_below_its_minimum_count_is_ever_called_worse():
    assert slice_status("channel:whatsapp", 40, 60).status == "too few to tell"
    assert slice_status("channel:whatsapp", 0, 99).status == "too few to tell"
    assert slice_status("channel:whatsapp", 66, 100).status == "worse"


def test_a_slice_with_no_baseline_is_shown_and_never_judged():
    row = slice_status("channel:fax", 1, 500)
    assert (row.status, row.baseline, row.rate) == ("no baseline", None, 0.002)
    phone = slice_status("channel:phone", 40, 60)
    assert (phone.status, phone.baseline) == ("no baseline", None)


def test_a_slice_with_no_scored_requests_is_an_error():
    with pytest.raises(ValueError, match="channel:email has no scored requests"):
        slice_status("channel:email", 0, 0)


# cost_status


def test_the_budget_is_burning_fast_over_the_week_and_the_last_day():
    cost = cost_status(DATA.costs)
    assert (cost.spent_7d, cost.budget_per_day, cost.burn_7d, cost.burn_1d, cost.alert) == (
        Decimal("52.78"),
        Decimal(4),
        1.885,
        2.328,
        True,
    )


def test_one_busy_day_alone_does_not_fire_the_cost_alert():
    cost = cost_status(days("3", "3", "3", "3", "3", "3", "12"))
    assert (cost.burn_7d, cost.burn_1d, cost.alert) == (1.071, 3.0, False)
    assert cost_status(days("6", "6", "6", "6", "6", "6", "5.9")).alert is False
    assert cost_status(days("6", "6", "6", "6", "6", "6", "6")).alert is True
    nearly = cost_status(days("6", "6", "6", "6", "6", "6", "5.9984"))
    assert (nearly.burn_7d, nearly.burn_1d, nearly.alert) == (1.5, 1.5, False)


def test_cost_reads_only_the_last_seven_days_and_needs_seven():
    assert cost_status(days("100", *["1"] * 7)).spent_7d == Decimal(7)
    with pytest.raises(ValueError, match="cost needs 7 days, and there are 6"):
        cost_status(days(*["1"] * 6))


# dashboard


def test_every_alert_names_its_owner_and_no_alert_is_on_a_slice_too_small_to_tell():
    board = dashboard(DATA, "quality-gate-spec", 1)
    assert [(alert.signal, alert.subject, alert.owner) for alert in board.alerts] == [
        ("mix", "channel:phone", "Evals engineer, quality gate team"),
        ("quality", "channel:whatsapp", "Planning desk lead, acme-logistics"),
        ("cost", "cost", "Engagement lead, quality gate team"),
    ]
    assert board.alerts[1].text == "channel:whatsapp passes 84.4% of 900 requests, below its baseline of 93.0%"
    assert board.alerts[2].text == (
        "the model calls are spending the budget 1.89 times as fast as it lasts over 7 days, and 2.33 times over the"
        " last day"
    )


def test_a_significant_shift_is_an_alert_with_its_index():
    data = DATA.model_copy(update={"mix": {"channel:email": 1000, "channel:whatsapp": 4000}})
    alert = dashboard(data, "quality-gate-spec", 1).alerts[0]
    assert (alert.subject, alert.text) == ("mix", "the mix of requests has moved from last month (PSI 4.3279)")


def test_counts_in_an_alert_are_written_with_commas():
    data = DATA.model_copy(update={"scores": {"channel:whatsapp": (1000, 1500)}})
    assert "passes 66.7% of 1,500 requests" in dashboard(data, "quality-gate-spec", 1).alerts[1].text


def test_the_dashboard_document_reads_back_as_itself():
    board = dashboard(DATA, "quality-gate-spec", 1)
    text = dashboard_json(board)
    assert Dashboard.model_validate(json.loads(text)) == board
    assert json.loads(text)["spec_version"] == 1 and json.loads(text)["week"] == "2027-03-01"
