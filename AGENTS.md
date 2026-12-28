# AGENTS.md

The acme-logistics AI quality gate (Python, pydantic, OpenTelemetry), carried on from the capstone of course 5,
[icode-course-fde-evals](https://github.com/IcodeNet/icode-course-fde-evals). Read README.md for what it does.

## Commands

```bash
pip install -e ".[dev]"            # install
ruff check .                       # lint
ruff format --check .              # layout
pytest                             # offline tests, recorded data only
python -m quality_gate.<module>    # run one part, e.g. quality_gate.ci_gate (exits 1 on purpose: it blocks 9b7e4d2)
```

## Rules

- One module per capstone step, each standing alone as its step built it. README.md's "Changes since the course"
  lists every way the code differs from the course's solution, each with a test in `tests/test_edge_cases.py`.
- A criterion with a bar of 1 ("never") is checked before any count, and can never be quarantined or overridden.
- Redaction is the only way to the trace exporter. Never add a second processor or exporter beside it.
- Invented data only. acme-logistics, its customers, postcodes, phone numbers and commits are made up; email
  domains end in `.example`. No real person's or business's data, anywhere.
- Tests and CI run offline on the files in `quality_gate/data`; never call a model or the network in a test.
- Pin dependencies to the versions course 5 pins.
- Every change updates the README where it changes what a reader sees.
- British English, present tense, plain words; explain any technical term.
- Keep it small and readable. Licence: free to use, not to copy or resell (see LICENSE).
