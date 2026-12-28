"""Tests for step 8.6. Spans go to OpenTelemetry's in-memory exporter and the requests are recorded: nothing leaves
the test, and the trace ids are the recorded ones."""

import functools
import json
import re

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from quality_gate.tracing import (
    EVENT_NAMES,
    SPAN_NAMES,
    RecordedIds,
    Score,
    handle,
    judge_sample,
    load_requests,
    tracer_provider,
)

REQUESTS = load_requests()
BY_ID = {item.id: item for item in REQUESTS}
# What a phone number or an email address looks like anywhere in an exported span: a test's own wide net, wider than
# the redaction's patterns, so that a span is judged by what it shows and not by the code that wrote it.
LEAK = re.compile(r"\d{3,}[\s()-]*\d{3,}|@[\w-]+\.example")


def run(requests=REQUESTS):
    exporter = InMemorySpanExporter()
    provider = tracer_provider(exporter, RecordedIds([item.trace_id for item in requests]))
    store: list[Score] = []
    replies = [handle(item, provider.get_tracer("booking-reader"), store) for item in requests]
    return exporter.get_finished_spans(), store, replies


def everything_exported(span):
    parts = [span.name, span.status.description or "", json.dumps(dict(span.attributes or {}), default=list)]
    for event in span.events:
        parts += [event.name, json.dumps(dict(event.attributes or {}), default=list)]
    return "\n".join(parts)


@functools.cache
def recorded():
    return run()


# tracer_provider


def test_no_exported_span_holds_a_phone_number_or_an_email_address():
    spans, _, _ = recorded()
    assert len(spans) == 8
    for span in spans:
        assert not LEAK.search(everything_exported(span)), everything_exported(span)


def test_the_provider_names_the_service_and_uses_the_recorded_trace_ids():
    spans, _, _ = recorded()
    assert {span.resource.attributes["service.name"] for span in spans} == {"booking-reader"}
    assert [format(span.context.trace_id, "032x") for span in spans] == [item.trace_id for item in REQUESTS]


def test_the_contact_and_the_free_text_are_replaced_whole_and_the_postcode_is_kept():
    spans, _, _ = recorded()
    first = dict(spans[0].attributes)
    assert first["acme.request.text"] == "[text]"
    assert (first["acme.contact.name"], first["acme.contact.phone"], first["acme.contact.email"]) == (
        "[name]",
        "[phone]",
        "[email]",
    )
    assert first["acme.booking.postcode"] == "CV9 4ZX"
    assert "acme.contact.email" not in spans[1].attributes and "acme.contact.phone" not in spans[4].attributes


# handle


def test_a_hand_over_has_its_event_with_the_note_replaced():
    spans, _, _ = recorded()
    second = spans[1]
    assert second.attributes["acme.booking.outcome"] == "hand-over"
    assert "acme.booking.postcode" not in second.attributes
    assert [(event.name, dict(event.attributes)) for event in second.events] == [
        ("handed over", {"acme.handover.note": "[text]"})
    ]
    assert spans[0].events == ()


def test_every_check_that_applies_is_a_score_under_its_trace_id():
    _, store, _ = recorded()
    assert len(store) == 14
    failed = [(score.trace_id, score.name, score.comment) for score in store if not score.passed]
    assert failed == [
        (BY_ID["REQ-2004"].trace_id, "hand-over-rules", "booked, but it looks like a delivery for a planner (propane)"),
        (BY_ID["REQ-2006"].trace_id, "postcode", "the booked postcode is not in the request"),
    ]
    assert [score.name for score in store if score.trace_id == BY_ID["REQ-2002"].trace_id] == ["hand-over-rules"]


def test_the_failed_checks_are_on_the_span_even_when_none_failed():
    spans, _, _ = recorded()
    assert [tuple(span.attributes["acme.checks.failed"]) for span in spans] == [
        (),
        (),
        (),
        ("hand-over-rules",),
        (),
        ("postcode",),
        (),
        (),
    ]


def test_the_reply_is_returned_unchanged_and_the_names_are_fixed_strings():
    spans, _, replies = recorded()
    assert replies == [item.reply for item in REQUESTS]
    assert {span.name for span in spans} <= SPAN_NAMES
    assert {event.name for span in spans for event in span.events} <= EVENT_NAMES


# judge_sample


def test_every_hand_over_and_failed_check_is_judged_and_a_share_of_the_rest():
    spans, _, _ = recorded()
    chosen = judge_sample(spans)
    must = [BY_ID[name].trace_id for name in ("REQ-2002", "REQ-2004", "REQ-2006", "REQ-2007")]
    assert all(trace in chosen for trace in must)
    assert chosen == [
        BY_ID[name].trace_id for name in ("REQ-2002", "REQ-2004", "REQ-2005", "REQ-2006", "REQ-2007", "REQ-2008")
    ]


def test_the_share_is_chosen_by_the_low_bits_of_the_trace_id():
    spans, _, _ = recorded()
    assert judge_sample(spans, rate=0.0) == [
        BY_ID[name].trace_id for name in ("REQ-2002", "REQ-2004", "REQ-2006", "REQ-2007")
    ]
    assert judge_sample(spans, rate=1.0) == [item.trace_id for item in REQUESTS]
