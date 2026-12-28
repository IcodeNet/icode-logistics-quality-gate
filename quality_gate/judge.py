"""Step 8.4: the judge for the hand-over notes of the acme-logistics AI quality gate.

Q6 asks that every hand-over note tells the planner why. No code can mark that, so a judge does, as in Module 2, but
only where the planners have checked it. This step accepts the pinned judge slice by slice on a labelled sample,
checks a newer snapshot against the same sample before anyone moves to it, and marks the golden set's notes: by
the judge on the slices where it is accepted, and by a planner everywhere else. Every note, label and verdict is
invented, and every verdict is recorded, so nothing calls a model. Run it with `python -m quality_gate.judge`.
"""

import json
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).parent / "data"
Z95 = 1.96
# Step 2.2's rule, agreed with the Head of Operations before the sample was labelled: the judge counts on a slice only
# if, at 95% confidence, it passes at most 15% of the notes a planner fails, measured on at least 20 such notes.
MAX_LENIENT = 0.15
MIN_FAILS = 20
Verdict = Literal["pass", "fail", "no verdict"]
Label = Literal["pass", "fail"]


class Row(BaseModel):
    """One note of the labelled sample: its slice, the planner's label (None when unlabelled) and the judge's
    verdict, with the snapshot that gave it. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    slice: str
    planner: Literal["pass", "fail"] | None
    judge: Verdict
    model: str


class Case(BaseModel):
    """A golden case, read for its id, tags and criteria. Given."""

    model_config = ConfigDict(extra="allow", frozen=True)

    id: str
    tags: list[str]
    criteria: list[str]


class Mark(BaseModel):
    """How one golden note is marked: "pass" or "fail", by "judge" or "planner", or None by None while it waits for
    a planner. Given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case: str
    slice: str
    mark: Literal["pass", "fail"] | None
    by: Literal["judge", "planner"] | None


def load_rows(name: str) -> list[Row]:
    """A labelled sample, one row per line. Given."""
    lines = (HERE / name).read_text(encoding="utf-8").splitlines()
    return [Row.model_validate_json(line) for line in lines if line.strip()]


def load_cases(path: Path = HERE / "cases.jsonl") -> list[Case]:
    """The golden cases of logistics-stress@v1. Given."""
    return [Case.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_json(name: str) -> Any:
    """A JSON file in the data folder. Given."""
    return json.loads((HERE / name).read_text(encoding="utf-8"))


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


def accepted(lenient: int, fails: int) -> bool:
    """Step 2.2's rule: at least MIN_FAILS failed notes, and the upper end of the lenient rate's interval at most
    MAX_LENIENT. Given."""
    return fails >= MIN_FAILS and wilson(lenient, fails)[1] <= MAX_LENIENT


def slice_of(case: Case) -> str:
    """The case's channel slice. Given."""
    return next(tag for tag in case.tags if tag.startswith("channel:"))


def lenience(rows: Sequence[Row]) -> dict[str, tuple[int, int]]:
    """For each slice in sorted order, (lenient, fails): the notes a planner failed that the judge passed, out of
    the notes a planner failed that have a verdict. A row with no planner label, or with "no verdict", is in neither
    number: an unlabelled note says nothing about the judge, and "no verdict" is not a pass (step 2.1).
    """
    counts: dict[str, list[int]] = {}
    for row in rows:
        if row.planner != "fail" or row.judge == "no verdict":
            continue
        found = counts.setdefault(row.slice, [0, 0])
        found[0] += row.judge == "pass"
        found[1] += 1
    return {name: (counts[name][0], counts[name][1]) for name in sorted(counts)}


def accepted_slices(rows: Sequence[Row]) -> list[str]:
    """The slices, sorted, where the judge in `rows` is accepted by `accepted` on its lenience."""
    return [name for name, (lenient, fails) in lenience(rows).items() if accepted(lenient, fails)]


def judge_regressions(old: Sequence[Row], new: Sequence[Row]) -> list[str]:
    """Every slice, sorted, where the old snapshot is accepted and the new one, on the same notes, is not, as
    "<slice>: lenient on <a> of <n> failed notes with <old model> and <b> of <m> with <new model>". A slice with no
    failed notes in the new rows is not accepted, with 0 of 0. The models are the `model` of the first row of each.
    """
    before, after = lenience(old), lenience(new)
    old_model, new_model = old[0].model, new[0].model
    found = []
    for name in accepted_slices(old):
        lenient, fails = before[name]
        new_lenient, new_fails = after.get(name, (0, 0))
        if not accepted(new_lenient, new_fails):
            found.append(
                f"{name}: lenient on {lenient} of {fails} failed notes with {old_model}"
                f" and {new_lenient} of {new_fails} with {new_model}"
            )
    return found


def note_marks(
    cases: Sequence[Case], verdicts: dict[str, Verdict], planner: dict[str, Label], accepted_on: Sequence[str]
) -> list[Mark]:
    """A Mark for every golden case that lists Q6, in the set's order.

    - On a slice in `accepted_on`: the judge's verdict when it is "pass" or "fail", by "judge". With "no verdict",
      or no verdict at all, the planner's label when there is one, by "planner".
    - On any other slice: the planner's label when there is one, by "planner". Never the judge's verdict, whatever
      it says: the judge has not been shown to agree with the planners there.
    - With neither: mark and by are None, and the note waits for a planner.
    """
    marks = []
    for case in cases:
        if "Q6" not in case.criteria:
            continue
        name = slice_of(case)
        verdict = verdicts.get(case.id)
        label = planner.get(case.id)
        if name in accepted_on and verdict in ("pass", "fail"):
            marks.append(Mark(case=case.id, slice=name, mark=verdict, by="judge"))
        elif label is not None:
            marks.append(Mark(case=case.id, slice=name, mark=label, by="planner"))
        else:
            marks.append(Mark(case=case.id, slice=name, mark=None, by=None))
    return marks


if __name__ == "__main__":
    old, new = load_rows("calibration-20261201.jsonl"), load_rows("calibration-20270301.jsonl")
    accepted_on = accepted_slices(old)
    print(f"{old[0].model} is accepted on {', '.join(accepted_on)}")
    print("\n".join(judge_regressions(old, new)) or "the new snapshot keeps every slice")
    recorded = load_json("verdicts.json")
    marks = note_marks(load_cases(), recorded["verdicts"], load_json("planner-labels.json"), accepted_on)
    marked = [item for item in marks if item.mark is not None]
    passed = sum(item.mark == "pass" for item in marked)
    waiting = [item.case for item in marks if item.mark is None]
    print(f"Q6: {passed} of {len(marked)} notes pass; waiting for a planner: {', '.join(waiting) or 'none'}")
