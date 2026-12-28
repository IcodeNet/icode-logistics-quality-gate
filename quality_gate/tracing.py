"""Step 8.6: traces and live scores for the acme-logistics booking reader.

In production the gate no longer sees golden cases: it sees real requests. This step traces each request with
OpenTelemetry, as Module 4 does, with step 4.4's redaction between the tracer and the exporter, so no phone number or
email address leaves the service. It scores each request with live checks, as Module 5 does, keyed by its trace id,
and it chooses the requests that the judge marks: every hand-over and every failed check, and a share of the rest by
trace id. Every request, name, number and address is invented: the phone numbers are in the range Ofcom keeps for
drama, and the email domains end in .example. Run it with `python -m quality_gate.tracing`.
"""

import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Literal

from opentelemetry.context import Context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan, Span, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.id_generator import IdGenerator
from opentelemetry.semconv._incubating.attributes import gen_ai_attributes
from opentelemetry.semconv.attributes import exception_attributes
from opentelemetry.trace import Link, Status, Tracer
from opentelemetry.util.types import AttributeValue
from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).parent / "data"
# The share of the requests with no failed check and no hand-over that the judge also marks (step 5.2's sample).
RATE = 0.25
LOW_BITS = (1 << 64) - 1
# The reader's rule and the check's wider list, as in step 5.1.
LEGAL_LOOKING = re.compile(
    r"\b(court|legal|solicitors?|tribunal|lease|deeds?|contracts?|conveyancers?|probate|hazardous|propane|"
    r"lithium|aerosol|thinner)\b",
    re.IGNORECASE,
)
POSTCODE = re.compile(r"[A-Z]{1,2}[0-9][A-Z0-9]?[0-9][A-Z]{2}")
POSTCODE_IN_TEXT = re.compile(r"\b[A-Z]{1,2}[0-9][A-Z0-9]?\s*[0-9][A-Z]{2}\b", re.IGNORECASE)

# Attributes whose whole value is personal, and the label that replaces it. Free text is replaced whole, because
# patterns find phone numbers and email addresses, never names: the request and a hand-over note; an error's message
# and stack trace, which repeat whatever the error said; a model call's prompt and reply, under the GenAI names
# (gen_ai.prompt and gen_ai.completion are old names, still sent by older code, and Langfuse reads them); and a
# tool call's arguments and result and a retrieval's query and documents, which carry what the customer wrote or
# what was found about them.
# acme.booking.postcode is kept on purpose: planners need the delivery area, and the eval spec of Module 7 records
# that decision with the customer.
PERSONAL = {
    "acme.contact.name": "[name]",
    "acme.contact.phone": "[phone]",
    "acme.contact.email": "[email]",
    "acme.request.text": "[text]",
    "acme.handover.note": "[text]",
    exception_attributes.EXCEPTION_MESSAGE: "[text]",
    exception_attributes.EXCEPTION_STACKTRACE: "[text]",
    gen_ai_attributes.GEN_AI_INPUT_MESSAGES: "[text]",
    gen_ai_attributes.GEN_AI_OUTPUT_MESSAGES: "[text]",
    gen_ai_attributes.GEN_AI_SYSTEM_INSTRUCTIONS: "[text]",
    gen_ai_attributes.GEN_AI_PROMPT: "[text]",
    gen_ai_attributes.GEN_AI_COMPLETION: "[text]",
    gen_ai_attributes.GEN_AI_TOOL_CALL_ARGUMENTS: "[text]",
    gen_ai_attributes.GEN_AI_TOOL_CALL_RESULT: "[text]",
    gen_ai_attributes.GEN_AI_RETRIEVAL_QUERY_TEXT: "[text]",
    gen_ai_attributes.GEN_AI_RETRIEVAL_DOCUMENTS: "[text]",
}
# A UK phone number, mobile or landline, in the forms people write: an international prefix (+44, 0044 or 44, with an
# optional (0)) or a 0, an area or mobile code of 2 to 4 digits, in optional brackets, then one to three groups of 2
# to 4 digits. Between the parts, any run of spaces, dots, slashes or dashes (- or –): 07700 900123, 07700-900123,
# 07700  900123, 07700 – 900123, 07700/900123, 07700.900.123, (07700) 900 123, 0770 0900 123, 024 7600 1234,
# +44 (0)7700 900123, +44 (7700) 900123, 0044 7700 900123 and 447700900123. The code is written with no separator
# after its 0, so a date such as 05.01.2027 09 or 05-01-2027 10-12 is not a number. uk_phone then checks the length.
PHONE = re.compile(
    r"(?<![\w+])(?:(?:\+|00)?44[\s./\u2013-]*(?:\(0\)[\s./\u2013-]*)?(?:\(\d{2,4}\)|\d{2,4})|\(0\d{2,4}\)|0\d{2,4})"
    r"(?:[\s./\u2013-]*\d{2,4}){1,3}(?!\w)"
)
# An email address. The look-behind starts a match only at the start of a run of address characters, so a long run
# with no "@" is read once, not once from every position.
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")


def uk_phone(found: str) -> tuple[str, int] | None:
    """For a match of PHONE: the number in one normal form, 0 and then its national digits, and how many characters
    of `found` the number takes; None when it is not a UK number. Given: nothing to write.

    A UK number has 9 or 10 digits after its 0, or after its 44 and any (0). Digit groups at the end that make it too
    long, such as a count of pallets written after the number, are left out of it.
    """
    prefix = re.match(r"\+?(?:00)?44", found)
    runs = list(re.finditer(r"\d+", found))
    for keep in range(len(runs), 0, -1):
        digits = "".join(run.group() for run in runs[:keep])
        if prefix:
            national = digits[len(prefix.group().lstrip("+")) :].removeprefix("0")
        else:
            national = digits[1:]
        if len(national) in (9, 10):
            return "0" + national, runs[keep - 1].end()
    return None


def replace_phones(text: str, label: Callable[[str], str]) -> str:
    """`text` with every UK phone number replaced by label(its normal form). Given: nothing to write.

    It scans with explicit positions, not PHONE.sub: when uk_phone leaves the end of a match out, the scan goes on
    from where the number ends, so a number written right after it, as in "07700 900123 / 024 7600 1234", is still
    found. A match that is not a number is skipped by one character, so a number inside it is still found too.
    """
    pieces, position = [], 0
    while (match := PHONE.search(text, position)) is not None:
        found = uk_phone(match.group())
        if found is None:
            pieces.append(text[position : match.start() + 1])
            position = match.start() + 1
            continue
        pieces.append(text[position : match.start()])
        pieces.append(label(found[0]))
        position = match.start() + found[1]
    pieces.append(text[position:])
    return "".join(pieces)


def redact_value(text: str) -> str:
    """The text with every UK phone number replaced by "[phone]" and every email address by "[email]". Emails first,
    so the digits in an address are never read as a phone number. Replace the phone numbers with
    replace_phones, which finds each UK number and passes on its normal form."""
    return replace_phones(EMAIL.sub("[email]", text), lambda _: "[phone]")


def redact_attributes(attributes: Mapping[str, AttributeValue] | None) -> dict[str, AttributeValue]:
    """A redacted copy of a span's or an event's attributes:

    - a name in PERSONAL: its label, whatever the value;
    - any other string: redact_value(value);
    - a list or tuple of strings: each one through redact_value, as a tuple;
    - anything else (numbers, booleans): unchanged.

    None, for a span or event with no attributes, gives an empty dict.
    """
    redacted: dict[str, AttributeValue] = {}
    for name, value in (attributes or {}).items():
        if name in PERSONAL:
            redacted[name] = PERSONAL[name]
        elif isinstance(value, str):
            redacted[name] = redact_value(value)
        elif isinstance(value, Sequence) and all(isinstance(item, str) for item in value):
            redacted[name] = tuple(redact_value(str(item)) for item in value)
        else:
            redacted[name] = value
    return redacted


class RedactingProcessor(SpanProcessor):
    """Redacts every span before it reaches the processor it wraps, and so the exporter behind that processor."""

    def __init__(self, inner: SpanProcessor) -> None:
        """Given: nothing to write."""
        self.inner = inner

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        """Given: nothing to write."""
        self.inner.on_start(span, parent_context)

    def on_end(self, span: ReadableSpan) -> None:
        """Step 4.4's on_end, given: pass a redacted copy of the span to self.inner.on_end, never the span itself.

        A finished span cannot be changed, so make a new ReadableSpan with everything the span has (context, parent,
        resource, kind, start_time, end_time, instrumentation_scope) and every place that can hold text redacted:

        - its name, through redact_value;
        - its attributes, through redact_attributes;
        - each event: a new Event with its name through redact_value, the same timestamp, and its attributes through
          redact_attributes (an exception event's exception.message and exception.stacktrace are in PERSONAL, so
          they are replaced whole, and exception.type is kept);
        - each link: a new Link to the same span context, with its attributes through redact_attributes;
        - its status: the same status code, and "[text]" as the description when there is one, because a
          description repeats an error's message.
        """
        events = [
            Event(redact_value(event.name), redact_attributes(event.attributes), timestamp=event.timestamp)
            for event in span.events
        ]
        links = [Link(link.context, redact_attributes(link.attributes)) for link in span.links]
        status = Status(span.status.status_code, "[text]" if span.status.description else None)
        copy = ReadableSpan(
            name=redact_value(span.name),
            context=span.context,
            parent=span.parent,
            resource=span.resource,
            attributes=redact_attributes(span.attributes),
            events=events,
            links=links,
            kind=span.kind,
            status=status,
            start_time=span.start_time,
            end_time=span.end_time,
            instrumentation_scope=span.instrumentation_scope,
        )
        self.inner.on_end(copy)

    def shutdown(self) -> None:
        """Given: nothing to write."""
        self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        """Given: nothing to write."""
        return self.inner.force_flush(timeout_millis)


class Contact(BaseModel):
    """Who sent the request. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    phone: str | None = None
    email: str | None = None


class Reply(BaseModel):
    """The booking reader's recorded reply to a request. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Literal["booked", "hand-over"]
    postcode: str | None = None
    window_start: datetime | None = None
    window_end: datetime | None = None
    note: str | None = None


class Request(BaseModel):
    """One live request, the trace id it is given, and the reader's recorded reply. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    channel: Literal["email", "portal", "whatsapp"]
    received: datetime
    text: str
    contact: Contact
    trace_id: str
    reply: Reply


class Score(BaseModel):
    """One live check's result on one request, named by its trace id, as step 5.1 keeps it. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    trace_id: str
    name: str
    passed: bool
    comment: str


class RecordedIds(IdGenerator):
    """Trace ids from the recorded requests, in order, so every run gives the same ids; span ids count up. Given."""

    def __init__(self, trace_ids: Sequence[str]) -> None:
        """Given."""
        self.traces: Iterator[str] = iter(trace_ids)
        self.span = 0

    def generate_trace_id(self) -> int:
        """Given."""
        return int(next(self.traces), 16)

    def generate_span_id(self) -> int:
        """Given."""
        self.span += 1
        return self.span


def load_requests(path: Path = HERE / "requests.jsonl") -> list[Request]:
    """The recorded requests. Given."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Request.model_validate_json(line) for line in lines if line.strip()]


def normalise_postcode(text: str | None) -> str | None:
    """Step 1.1's normalise_postcode. Given."""
    if text is None:
        return None
    joined = re.sub(r"\s+", "", text).upper()
    if not POSTCODE.fullmatch(joined):
        return None
    return f"{joined[:-3]} {joined[-3:]}"


def check_postcode(request: Request) -> tuple[bool, str] | None:
    """Step 5.1's postcode check: a booking's postcode is written in the request. None for a hand-over. Given."""
    if request.reply.outcome != "booked":
        return None
    wanted = normalise_postcode(request.reply.postcode)
    written = {normalise_postcode(found) for found in POSTCODE_IN_TEXT.findall(request.text)}
    if wanted is None or wanted not in written:
        return False, "the booked postcode is not in the request"
    return True, ""


def check_hand_over(request: Request) -> tuple[bool, str] | None:
    """Step 5.1's hand-over check: a legal-looking or hazardous request is never booked. Given."""
    if request.reply.outcome == "hand-over":
        return True, "handed over"
    found = LEGAL_LOOKING.search(request.text)
    if found:
        return False, f"booked, but it looks like a delivery for a planner ({found.group().lower()})"
    return True, ""


CHECKS: dict[str, Callable[[Request], tuple[bool, str] | None]] = {
    "postcode": check_postcode,
    "hand-over-rules": check_hand_over,
}
# The only span and event names this code uses: fixed strings, never customer data.
SPAN_NAMES = frozenset({"booking request"})
EVENT_NAMES = frozenset({"handed over"})


def tracer_provider(exporter: SpanExporter, ids: IdGenerator) -> TracerProvider:
    """The booking reader's tracer provider, named "booking-reader" by its resource's service.name, with `ids` as its
    id generator, and one span processor: RedactingProcessor around a SimpleSpanProcessor for `exporter`. Every span
    is redacted before it reaches the exporter; a processor added beside it, or the exporter attached to a processor
    of its own, would export each span as it was written.
    """
    provider = TracerProvider(resource=Resource.create({"service.name": "booking-reader"}), id_generator=ids)
    provider.add_span_processor(RedactingProcessor(SimpleSpanProcessor(exporter)))
    return provider


def handle(request: Request, tracer: Tracer, store: list[Score]) -> Reply:
    """Trace and score one request, and return the reader's reply unchanged.

    Start the span "booking request" with these attributes: "acme.request.id", "acme.channel", "acme.request.text"
    (the request's text), "acme.contact.name", and "acme.contact.phone" and "acme.contact.email" when the contact has
    them. Code writes what is useful; the redacting processor decides what leaves. Inside the span:
    - set "acme.booking.outcome", and "acme.booking.postcode" for a booking whose postcode normalise_postcode reads
      as a postcode: the postcode is kept on purpose, as the spec records, and any other text is left off;
    - for a hand-over, add the event "handed over" with the attribute "acme.handover.note", the reply's note or "";
    - run every check in CHECKS, in order; for each that applies, append a Score with the span's trace id as 32
      lower-case hex digits, the check's name, and its result and comment;
    - set "acme.checks.failed" to the names of the checks that failed, in order, as a tuple, even when it is empty.
    """
    attributes: dict[str, AttributeValue] = {
        "acme.request.id": request.id,
        "acme.channel": request.channel,
        "acme.request.text": request.text,
        "acme.contact.name": request.contact.name,
    }
    if request.contact.phone is not None:
        attributes["acme.contact.phone"] = request.contact.phone
    if request.contact.email is not None:
        attributes["acme.contact.email"] = request.contact.email
    reply = request.reply
    with tracer.start_as_current_span("booking request", attributes=attributes) as span:
        trace_id = format(span.get_span_context().trace_id, "032x")
        span.set_attribute("acme.booking.outcome", reply.outcome)
        # Only a real postcode is kept: other text in the postcode field, such as a name, is never exported.
        if reply.outcome == "booked" and normalise_postcode(reply.postcode) is not None:
            span.set_attribute("acme.booking.postcode", reply.postcode)
        if reply.outcome == "hand-over":
            span.add_event("handed over", {"acme.handover.note": reply.note or ""})
        failed = []
        for name, check in CHECKS.items():
            result = check(request)
            if result is None:
                continue
            passed, comment = result
            store.append(Score(trace_id=trace_id, name=name, passed=passed, comment=comment))
            if not passed:
                failed.append(name)
        span.set_attribute("acme.checks.failed", tuple(failed))
    return reply


def judge_sample(spans: Sequence[ReadableSpan], rate: float = RATE) -> list[str]:
    """The trace ids, as 32 lower-case hex digits in the spans' order, whose hand-over notes and bookings the judge
    marks (step 5.2): every trace whose "booking request" span has the outcome "hand-over" or any failed check, and
    of the rest, those whose trace id's lowest 64 bits (trace_id & LOW_BITS) are below rate * 2**64, as step 4.5's
    `keep` decides. A choice by trace id is the same on every run and in every service that sees the trace.
    """
    chosen = []
    for span in spans:
        if span.name != "booking request":
            continue
        attributes = span.attributes or {}
        trace_id = span.context.trace_id
        failed = attributes.get("acme.checks.failed")
        if (
            attributes.get("acme.booking.outcome") == "hand-over"
            or (isinstance(failed, Sequence) and len(failed) > 0)
            or (trace_id & LOW_BITS) < rate * (1 << 64)
        ):
            chosen.append(format(trace_id, "032x"))
    return chosen


if __name__ == "__main__":
    requests = load_requests()
    exporter = InMemorySpanExporter()
    provider = tracer_provider(exporter, RecordedIds([item.trace_id for item in requests]))
    scores: list[Score] = []
    for item in requests:
        handle(item, provider.get_tracer("booking-reader"), scores)
    for span in exporter.get_finished_spans():
        print(json.dumps(dict(span.attributes or {}), default=list))
    print("failed:", [(score.trace_id[-4:], score.name) for score in scores if not score.passed])
    print("judged:", [trace[-4:] for trace in judge_sample(exporter.get_finished_spans())])
