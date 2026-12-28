"""Tests an independent review asked for after the course: branches the course's tests leave unchecked."""

from datetime import date, timedelta

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Link, Status, StatusCode

from quality_gate.ci_gate import MAX_DAYS, TODAY, Entry, gate, quarantine_problems, sign_test
from quality_gate.tracing import RecordedIds, redact_value, tracer_provider

# tracing: the status message and the links are redacted too


def test_a_spans_error_message_and_its_links_are_redacted():
    exporter = InMemorySpanExporter()
    ids = RecordedIds(["4bf92f3577b34da6a3ce929d0e0e4736", "5b8efff798038103d269b633813fc60c"])
    tracer = tracer_provider(exporter, ids).get_tracer("booking-reader")
    with tracer.start_as_current_span("earlier request") as earlier:
        context = earlier.get_span_context()
    with tracer.start_as_current_span(
        "booking request", links=[Link(context, {"acme.link.note": "sent by ana@shoes.example"})]
    ) as span:
        span.set_status(Status(StatusCode.ERROR, "call 07700 900123"))
    exported = exporter.get_finished_spans()[-1]
    assert (exported.status.status_code, exported.status.description) == (StatusCode.ERROR, "[text]")
    assert dict(exported.links[0].attributes or {}) == {"acme.link.note": "sent by [email]"}


def test_a_nine_digit_uk_number_such_as_a_freephone_number_is_redacted():
    assert redact_value("Ring 0800 123 456 for the depot.") == "Ring [phone] for the depot."


# ci_gate: the edges of the sign test and of the quarantine


def test_the_gate_blocks_only_when_p_is_below_alpha_not_at_it():
    baseline = {f"LS-{n:03d}": "passed" for n in range(1, 7)}
    candidate = dict.fromkeys(baseline, "failed")  # six regressions, no fixes: p = 0.03125
    p = sign_test(6, 0)
    assert gate(baseline, candidate, [], [], alpha=p).result == "inconclusive"
    assert gate(baseline, candidate, [], [], alpha=p + 0.001).result == "block"


def test_a_quarantine_entry_may_last_exactly_the_limit_and_not_a_day_more():
    def entry(until: date) -> Entry:
        return Entry(case_id="LS-090", owner="Reader engineer", reason="A flaky timeout.", until=until)

    assert quarantine_problems(entry(TODAY + timedelta(days=MAX_DAYS)), []) == []
    longer = TODAY + timedelta(days=MAX_DAYS + 1)
    assert quarantine_problems(entry(longer), []) == [
        f"LS-090: ends on {longer.isoformat()}, more than {MAX_DAYS} days away"
    ]
