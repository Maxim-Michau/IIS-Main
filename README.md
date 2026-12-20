# Expense AI

Expense AI is an offline-first expense tracker prototype for a typical UK student. It uses synthetic bank-style transactions to demonstrate an intelligent interaction loop: categorise confidently, ask when uncertain, learn from corrections, explain decisions, and suggest practical ways to spend less.

## Status and features

- **Working:** Dashboard, Inbox, Transactions, Advisor, Budgets, and Settings pages; local SQLite persistence; synthetic demo-data generation; category rules; confidence-based clarification; merchant-wide learning with undo; budgets and spending insights.
- **Working:** Rule, learned-merchant, fuzzy, context, recurrence, and optional machine-learning categorisation. The Advisor answers questions and produces deterministic savings recommendations grounded in stored transaction facts.
- **Optional:** Anthropic-backed categorisation and connection testing. The app works without a key; an enabled LLM sends requests to Anthropic.
- **Synthetic only:** MCC values, transactions, locations, and scripted feedback are generated examples. This repository does not connect to a real bank or provide Open Banking access. `OpenBankingSource` is deliberately unimplemented.
- **Local storage:** SQLite is the default. The database and optional model file are stored locally; `.env` is ignored by Git.

## Quick start

Python 3.11 or newer is required. From the repository root:

### Windows PowerShell

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python scripts/bootstrap.py
streamlit run src/expense_ai/ui/app.py
```

### macOS or Linux

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python scripts/bootstrap.py
streamlit run src/expense_ai/ui/app.py
```

Bootstrap creates the database, adds synthetic transactions only when it is empty, trains the model when enough labelled data is available, and prints the Streamlit command. An empty database can also be populated from the app's welcome screen.

Run the test suite with `python -m pytest -v`. Rebuild the measured evaluation report with `python -m scripts.evaluate`; its output is written to [`docs/evaluation_results.md`](docs/evaluation_results.md).

## Configuration

Copy `.env.example` to `.env` if you need to change local settings. Never commit `.env` or paste an API key into screenshots or logs.

| Variable | Default | Purpose |
|---|---|---|
| `EXPENSE_AI_DATABASE_URL` | Project-local `data/expense_ai.db` | Optional SQLAlchemy database URL; set a separate URL for tests or another local database. |
| `USE_LLM` | `false` | Enables the optional LLM categoriser when a key is configured. |
| `ANTHROPIC_API_KEY` | unset | Optional Anthropic credential; the UI keeps LLM controls disabled when absent. |
| `ANTHROPIC_MODEL` | `claude-haiku-5-5` | Model name used by optional Anthropic requests. |
| `EXPENSE_AI_DEBUG_TIMINGS` | `false` | Logs page render times to the rotating `logs/app.log` when enabled. |

Confidence thresholds, question caps, and other application tunables are in `expense_config/settings.py`.

## Architecture

```mermaid
flowchart LR
    Demo[SyntheticBankSource] --> Service[AppService]
    UI[Streamlit pages] --> Service
    Service --> Pipeline[Categorisation pipeline]
    Pipeline --> Methods[Rules · learned · fuzzy · ML · context · recurrence]
    Service --> DB[(Local SQLite)]
    Service --> Advisor[Offline Advisor and insights]
    Pipeline -. optional, configured key .-> LLM[Anthropic API]
```

## Repository layout

```text
expense_config/               Shared settings and default merchant rules
scripts/                      Bootstrap, evaluation, and user simulation
src/expense_ai/
  ai/                          Categorisation, clarification, feedback, Advisor
  insights/                    Budget and spending insight calculations
  models/                      Transactions, categories, questions, budgets
  services/                    Application service and pipeline factory
  sources/                     Synthetic, CSV, and unimplemented Open Banking sources
  storage/                     SQLAlchemy database and repository
  ui/                          Streamlit app, pages, views, theme, components
tests/                         Unit, service, and Streamlit AppTest coverage
docs/                          Evaluation evidence and screenshot instructions
```

## Evaluation summary

[`docs/evaluation_results.md`](docs/evaluation_results.md) reports three fixed seeds (`7`, `11`, `23`) over `2026-01-01`–`2026-06-30` (mean ± half-range across seeds). Accuracy was **64.19% ± 2.29 pp** for Rules only and Rules + fuzzy, and **74.29% ± 1.71 pp** for Rules + fuzzy + ML; adding context/recurrence did not change category accuracy. On 63 rule-unknown transactions per seed, MCC on/off accuracy was **28.13% ± 3.41 pp** in both arms. MCC changed mean confidence slightly but did not change auto-accept rate or precision. **Decision:** keep context/recurrence supporting-only; in this experiment they did not improve unseen-merchant accuracy, and the MCC confidence nudge did not move an auto-accept decision. Auto-accepted predictions had **100.00%** precision at a **64.19%** auto-accept rate; **35.81%** would generate a question. On unseen merchants, Rules only scored **0.00%**, while ML and the full cascade scored **32.38% ± 5.71 pp**.

With simulated feedback, held-out accuracy averaged **85.90%**, versus **74.29%** without feedback. The feedback run applied an average of 156 training answers and drained its queue; the no-feedback run averaged 275 pending and 0 queued questions. **Limitations:** synthetic transactions and three fixed seeds only; these results are not evidence of performance on real bank data. Per-method counts and setup are in the evaluation report.

## Limitations and verification

- Synthetic data only; no real-bank connectivity or Open Banking integration.
- Advisor answers are deterministic and offline-first. Optional LLM use requires network access and a user-provided Anthropic key.
- Evaluation is based on one seeded synthetic sample and must not be interpreted as real-world accuracy.
- Windows execution in CI is configured but was not manually run in this development environment.
- A manual visual review in a real browser was not completed for this pass.
- Host-integrated advisory and secret-scanning tools were unavailable; local dependency and credential-pattern checks were run.

## Screenshots and personal checks

Screenshot filenames and capture instructions are listed in [`scripts/capture_screenshots.md`](scripts/capture_screenshots.md). The screenshots are intentionally not fabricated or included.

**Personal checks and changes:** [This paragraph is reserved for the human author.]

## AI assistance and staged evidence

GitHub Copilot assisted with implementation and documentation; generated changes were checked against the tests and repository behavior. The final suite recorded **99 passed, 220 warnings in 29.33s**; Stage 6's pre-documentation run recorded **98 passed, 220 warnings in 13.36s**.

| Stage | Commit | Recorded test result |
|---|---|---|
| 0 · Repository hygiene | `aa015b0` | 66 passed in 4.36s |
| 1 · Functional correctness | `1bd6248` | 81 passed, 89 warnings in 6.19s |
| 2 · Design system | `206a5f1` | 84 passed, 89 warnings in 6.06s |
| 3 · Navigation and first run | `7f1bd10` | 84 passed, 206 warnings in 5.64s |
| 4 · Page workflows | `a1825c2` | 93 passed, 220 warnings in 7.36s |
| 5 · Interaction quality | `40e5b1c` | 94 passed, 220 warnings in 9.77s |
| 6 · Quality gates and CI | `58373ab` | 98 passed, 220 warnings in 13.36s |
| 7 · Documentation and evidence | This revision | 99 passed, 220 warnings in 29.33s |

Word count: 977 (whitespace-delimited, excluding this line).
