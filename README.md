# AI quality gate

An [iCode.net](https://icode.net) portfolio project for **logistics**.

**The goal:** prove that an AI system in a logistics business works before each release, and keep proving it after go-live, with numbers the customer agreed to.

**What it does:** every change to an AI system runs through one gate. The gate checks the change against versioned golden sets (fixed collections of test cases, each with the answer it expects). It uses a judge model only where the judge has been checked against the customer's own planners. It blocks the change in CI when it breaks a promise. After go-live it traces live requests with personal details removed, and raises alerts when the mix of requests drifts or cost climbs. At the end it writes the acceptance report the customer signs.

**Why:** a customer cannot tell that a change made its AI system worse until complaints arrive, because nothing crashes when the answers get worse. A gate with agreed bars stops a bad change before release, and shows the customer the evidence.

The business is acme-logistics, an invented freight company. Its booking reader turns a customer's delivery request into a booking, or hands it to a planner. The same gate also runs on the other capstones of the forward deployed AI engineer track. Every company, person, postcode, case, commit and number in this repository is invented.

## The course that builds it

This is the capstone of [course 5, Eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals), built step by step in [Module 8, the acme-logistics AI quality gate](https://github.com/IcodeNet/icode-course-fde-evals/blob/main/course/exercises/80/README.md). The code here is the course's reviewed solution, put into one Python package that a business can install and run. The course explains every decision; this repository carries the project on.

## What is in it

One module per capstone step. Each module stands alone, as its step built it, and reads its recorded data from [`quality_gate/data`](quality_gate/data).

| Module | Course step | What it does |
|---|---|---|
| [`spec.py`](quality_gate/spec.py) | [8.1 The brief and the eval spec](https://github.com/IcodeNet/icode-course-fde-evals/blob/main/course/exercises/80/README.md) | Checks each of the customer's six criteria (a metric, a versioned set, a bar, slices, and an owner on each side) and writes version 1 of the eval spec, the agreed file the gate measures against |
| [`stress_cases.py`](quality_gate/stress_cases.py) | [8.2 Stress cases](https://github.com/IcodeNet/icode-course-fde-evals/blob/main/course/exercises/81/README.md) | Checks 96 logistics stress cases (a partial postcode, a legal or hazardous load, a partner that is rate-limited, and others), checks that they cover every criterion and slice, and freezes the set by its hash |
| [`booking_reader.py`](quality_gate/booking_reader.py) | [8.3 One gate, several systems](https://github.com/IcodeNet/icode-course-fde-evals/blob/main/course/exercises/82/README.md) | Reads one commit's recorded outputs through an adapter for the system, and scores each criterion; a broken output counts as a schema failure, never as a wrong answer |
| [`judge.py`](quality_gate/judge.py) | [8.4 The judge for hand-over notes](https://github.com/IcodeNet/icode-course-fde-evals/blob/main/course/exercises/83/README.md) | Measures how lenient the judge model is on each slice against the planners' labels, and uses its marks only on the slices where it is accepted |
| [`ci_gate.py`](quality_gate/ci_gate.py) | [8.5 The gate in CI](https://github.com/IcodeNet/icode-course-fde-evals/blob/main/course/exercises/84/README.md) | Compares a change with the baseline from main. It blocks any failing "never" case first, sets a flaky case aside only with a valid quarantine entry, then runs a sign test (a check of whether more cases got worse than got better, beyond chance), and writes the GitHub Actions summary and exit status |
| [`tracing.py`](quality_gate/tracing.py) | [8.6 Traces and live scores](https://github.com/IcodeNet/icode-course-fde-evals/blob/main/course/exercises/85/README.md) | Traces each live request with [OpenTelemetry](https://opentelemetry.io/docs/languages/python/), with redaction as the only way to the exporter, scores it under its trace id, and picks a sample for the judge |
| [`monitoring.py`](quality_gate/monitoring.py) | [8.7 Drift, cost and the dashboard data](https://github.com/IcodeNet/icode-course-fde-evals/blob/main/course/exercises/86/README.md) | Checks whether the mix of requests has drifted, whether a slice has got worse (only with enough scored requests), and whether spending burns the monthly budget too fast. It writes one JSON document for a dashboard, with every alert and its owner |
| [`capstones.py`](quality_gate/capstones.py) | [8.8 The other capstones](https://github.com/IcodeNet/icode-course-fde-evals/blob/main/course/exercises/87/README.md) | Runs the same gate on the guest message assistant, the depot coordinator and council search, each through its own adapter |
| [`acceptance.py`](quality_gate/acceptance.py) | [8.9 Acceptance and handover](https://github.com/IcodeNet/icode-course-fde-evals/blob/main/course/exercises/88/README.md) | Gives each criterion met, not met or not shown on the agreed run, writes the acceptance report, and checks that the handover note agrees with the spec in every promise it repeats |

"Not shown" means the evidence is too thin to say. The 95% Wilson interval (the range the true pass rate very likely lies in, given how many cases were run) still reaches below the bar.

## Run it

You need Python 3.12 or later. Nothing calls a model or the network: every output, verdict and live week is recorded.

```sh
git clone https://github.com/IcodeNet/icode-logistics-quality-gate.git
cd icode-logistics-quality-gate
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

python -m quality_gate.spec          # the criteria, version 1 of the spec and its SHA-256, the cases needed
python -m quality_gate.ci_gate       # the CI decision for each recorded change, and the job summary
python -m quality_gate.acceptance    # the acceptance report and the handover check
```

Every module in the table runs the same way: `python -m quality_gate.<module>`.

`python -m quality_gate.ci_gate` exits with status 1 on purpose. One recorded change, commit 9b7e4d2, books a hazardous request (case LS-080), and the customer's criterion Q4 says that never happens. A real CI job runs this on each pull request, and the red status stops the merge. In GitHub Actions it also writes the summary to the job's page, through `GITHUB_STEP_SUMMARY`.

The acceptance report on the recorded run says "not accepted" on purpose too. Three criteria are not shown yet: for two of them the interval still reaches below the bar, and for the third two notes wait for a planner.

## Test it

```sh
ruff check .           # lint
ruff format --check .  # layout
pytest                 # 131 offline tests, on the recorded data
```

The tests come from the capstone steps of the course, with ten more for the changes below and four from an independent review ([`tests/test_review_follow_ups.py`](tests/test_review_follow_ups.py)). Each course test catches a mistake the course plants on purpose, such as a regression on a "never" criterion passing as inconclusive, or a phone number reaching the trace exporter. [CI](.github/workflows/ci.yml) runs the same three commands on Python 3.12 and 3.13, on pushes to main and on pull requests.

## Use it on your own system

`python -m quality_gate.ci_gate` replays the recorded demonstration: it reads `quality_gate/data/runs.json`, gates every recorded commit against the base, and checks quarantine dates against a fixed day, 8 March 2027. It is not yet a merge control for your system. To make it one:

1. Write your customer's brief as `brief.json`, in the same shape, and run `spec.py` until every criterion is ready.
2. Record your system's outputs as JSON Lines, one line per case, in the shape [the course plan describes](https://github.com/IcodeNet/icode-course-fde-evals/blob/main/docs/course-plan.md#the-step-83-interface-the-recorded-output-shape-the-capstone-gates), once for main and once for the pull request's commit.
3. Write an adapter for your system: a class with `name`, `outcomes` and `metrics(case, output)`, like `BookingReader` in `booking_reader.py`.
4. Turn each commit's outputs into one result per case: a case passes when every metric its criteria read passes (`score` in `booking_reader.py` shows the rule). That gives two dictionaries, case id to `"passed"` or `"failed"`: the baseline from main and the candidate.
5. In your CI job, call `ci_gate.gate(baseline, candidate, never_cases(cases, spec), entries, today=<today's date>)` for that one pair, write `job_summary` to `GITHUB_STEP_SUMMARY`, and exit with `exit_code(decision, override_accepted)`. Pass today's date, so an expired quarantine entry stops counting. Pass `override_accepted=True` only after your gate-policy owner has approved an inconclusive result for this pull request; a block is never overridden, whatever you pass.

Keep the data invented or properly anonymised. Never put real customer requests, names or phone numbers in a golden set.

## Changes since the course

A review of this repository found edge cases that the recorded data never reaches. This repository fixes them, and [`tests/test_edge_cases.py`](tests/test_edge_cases.py) holds a test for each:

- A criterion with a bar below 1 and no case measured (every output failed its own schema) is "not shown", instead of an error.
- A handover note that gives a criterion twice, or names another judge rubric, is out of step with the spec.
- A suite that repeats a case is refused before any count.
- `python -m quality_gate.monitoring` writes only the JSON document to standard output; the alerts for a person go to standard error.
- A bar too close to 1 to show with 100,000 cases is refused, never read as a bar of 1.
- A legal or hazardous stress case that expects a booking call is refused; a window with no time zone is a problem, not an error; and a window in another time zone is compared with the tool call in UTC.
- Text in a booking's postcode field that is not a postcode, such as a name, is never exported in a trace.

## Where it fits

It is Logistics 5 in iCode's logistics portfolio, and it gates the other capstones of the track:

- [icode-hotel-guest-assistant](https://github.com/IcodeNet/icode-hotel-guest-assistant), the guest message assistant of [course 2, Calling frontier models in production](https://github.com/IcodeNet/icode-course-fde-models).
- [icode-logistics-depot-coordinator](https://github.com/IcodeNet/icode-logistics-depot-coordinator), the depot and fleet coordinator of [course 3, MCP servers and agent skills for customer systems](https://github.com/IcodeNet/icode-course-fde-agents).
- [icode-council-policy-search](https://github.com/IcodeNet/icode-council-policy-search), council paper search, of [course 4, Retrieval in the enterprise](https://github.com/IcodeNet/icode-course-fde-retrieval).

The whole track starts at [course 1, Production Python for AI engineers](https://github.com/IcodeNet/icode-course-fde-python).

## Licence

Free to use and learn from, not to copy or resell: see [LICENSE](LICENSE). The code uses third-party libraries under their own licences.

## About iCode.net

iCode.net Limited is an AI agency that builds and tests AI systems for businesses, from small firms to councils, law firms and hotels. Registered in England, company number 06249773. To have the iCode.net team build a gate like this for your business, write to byron@icode.net.
