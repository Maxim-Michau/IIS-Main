# Expense AI
Prose word count: 823 words (prose paragraphs and list items; excludes headings, tables, fenced code, inline code, link destinations, and this line).

Expense AI is an offline-first expense tracker prototype for a typical UK student. It uses synthetic bank-style transactions to demonstrate an intelligent interaction loop: categorise confidently, ask when uncertain, learn from corrections, explain decisions, and suggest practical ways to spend less.

## Status and technology

- **Project status:** prototype for an assessed university project; the transaction source is synthetic, not a real bank.
- **Technology:** Python 3.11+, SQLAlchemy 2.0, pandas 2.x, scikit-learn, Streamlit 1.40.x, Plotly, SQLite, and pytest.
- **Implemented and tested:** Dashboard, Inbox, Transactions, Advisor, Budgets, Settings, local persistence, category learning with undo, confidence-based questions, and synthetic simulation scenarios.
- **Optional:** Anthropic-backed categorisation and connection testing. The app runs without a key; actual remote LLM calls were not made during this pass.
- **Not implemented:** Open Banking. `OpenBankingSource` deliberately raises `NotImplementedError`.
- **Local storage:** SQLite is the default. Database and model files remain local; `.env` is ignored by Git.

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

Run the suite with `python -m pytest -v`, lint with `ruff check .`, and regenerate the deterministic evaluation report with `python -m scripts.evaluate`.

## Configuration

Copy `.env.example` to `.env` to override local settings. Never commit `.env` or paste an API key into screenshots or logs.

| Variable | Default | Purpose |
|---|---|---|
| `EXPENSE_AI_DATABASE_URL` | Project-local `data/expense_ai.db` | Optional SQLAlchemy database URL; set a separate URL for tests or another local database. |
| `USE_LLM` | `false` | Enables the optional LLM categoriser when a key is configured. |
| `ANTHROPIC_API_KEY` | unset | Optional Anthropic credential; the UI keeps LLM controls disabled when absent. |
| `ANTHROPIC_MODEL` | `claude-haiku-5-5` | Model name used by optional Anthropic requests. |
| `EXPENSE_AI_DEBUG_TIMINGS` | `false` | Logs page render times to rotating `logs/app.log` when enabled. |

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

## Repository layout and additional files

```text
expense_config/               Shared settings and default merchant rules
scripts/                      Bootstrap, evaluation, simulation, and checks
src/expense_ai/
  ai/                          Categorisation, clarification, feedback, Advisor
  insights/                    Budget and spending insight calculations
  models/                      Transactions, categories, questions, budgets
  services/                    Application service and pipeline factory
  sources/                     Synthetic, CSV, and unimplemented Open Banking sources
  storage/                     SQLAlchemy database and repository
  ui/                          Streamlit app, pages, views, theme, components
tests/                         Unit, service, quality-gate, and AppTest coverage
docs/                          Evaluation evidence and screenshot instructions
```

Additional files include `expense_config/default_rules.json` (packaged merchant rules), `scripts/evaluate.py` (evaluation/report generator), `scripts/readme_wordcount.py` (reproducible prose count), and `scripts/check_tracked_artifacts.py` (CI guard against committed local databases, models, `.env`, or egg-info).

## Evaluation summary

[`docs/evaluation_results.md`](docs/evaluation_results.md) reports results over `2026-01-01`–`2026-06-30` using seeds 7, 11, and 23; `±` is half the observed range. Held-out category accuracy was **64.19% ± 2.29 percentage points** for Rules only and Rules + fuzzy, and **74.29% ± 1.71 points** for Rules + fuzzy + ML. Adding context/recurrence did not change accuracy. The full cascade auto-accepted **64.19% ± 2.29 points**, asked on **35.81% ± 2.29 points**, and had **100.00%** precision among auto-accepted predictions.

On 63 rule-unknown transactions per seed, MCC on/off accuracy was **28.13% ± 3.41 points** in both arms. MCC was populated in the on arm and set to `None` in the off arm; its confidence nudge did not cross an auto-accept threshold. Known-merchant accuracy was **84.76% ± 3.21 points** for ML/full cascade; unseen-merchant accuracy was **0.00%** for Rules only and **32.38% ± 5.71 points** for ML/full cascade. Simulated feedback yielded **85.90%** held-out accuracy versus **74.29%** without feedback, applying an average of 156 training answers.

**Decision:** context and recurrence remain supporting-only. These synthetic results show no unseen-merchant accuracy improvement from adding them, and MCC did not change accuracy, auto-accept rate, or auto-accept precision. **Limitations:** generated transactions and merchant patterns only; three fixed seeds do not establish performance on real bank data. The report includes per-method fire counts, known/unseen splits, confidence metrics, and the complete ablations.

## Development record

Links below point to the recorded GitHub commit. Older incremental commits did not record a pytest summary in their commit messages; those results are marked **Not recorded** rather than reconstructed. The November milestone test results are transcribed from the earlier committed development record. December results are the summaries recorded with each commit.

### Initial scaffold and incremental fixes · 24–25 November 2026

| Date | Commit | One-line change | Test result recorded |
|---|---|---|---|
| 24 Nov | [5fa36bf](https://github.com/Maxim-Michau/IIS-Main/commit/5fa36bf09161c7e19ff734597e0b21fcf2a56cf8) | Initial repository commit. | Not recorded |
| 24 Nov | [5223ed6](https://github.com/Maxim-Michau/IIS-Main/commit/5223ed69c64d31bd9a5ee000d8b7643e89c46f72) | Initial implementation plan. | Not recorded |
| 24 Nov | [04b3887](https://github.com/Maxim-Michau/IIS-Main/commit/04b38870ab46fbeff49fb9f34432613e961f8503) | Added project skeleton, models, database, and repository tests. | Not recorded |
| 24 Nov | [e5de02c](https://github.com/Maxim-Michau/IIS-Main/commit/e5de02cd8bd2c23257ce9ae4a56ed5507a25db8e) | Added synthetic bank sources and transaction generation. | Not recorded |
| 24 Nov | [88bcee1](https://github.com/Maxim-Michau/IIS-Main/commit/88bcee1a0d9b21f814fc963830fb834e12c488e8) | Added rule categorisation, pipeline, and ingestion service. | Not recorded |
| 24 Nov | [995f56b](https://github.com/Maxim-Michau/IIS-Main/commit/995f56b8e67c897b484a6b97567c34bd98334893) | Integrated simulation, Advisor, insights, UI, and evaluation. | Not recorded |
| 24 Nov | [82fbb09](https://github.com/Maxim-Michau/IIS-Main/commit/82fbb09d5964869c9c75d589ec23d6deafd4478d) | Fixed package imports and pytest paths. | Not recorded |
| 24 Nov | [1f353d2](https://github.com/Maxim-Michau/IIS-Main/commit/1f353d2be9de0b8fbd37955e2e566025c65a16bf) | Wired Streamlit views and pipeline factory. | Not recorded |
| 24 Nov | [1971e69](https://github.com/Maxim-Michau/IIS-Main/commit/1971e698b057a0f48aea0129903ad38cb19d581d) | Expanded categorisation, clarification, and learning flows. | Not recorded |
| 24 Nov | [e46b2df](https://github.com/Maxim-Michau/IIS-Main/commit/e46b2df28f943bde2a9c3cdded9fcdd5cff1ca1d) | Added evaluation and feedback simulation. | Not recorded |
| 24 Nov | [2ec138f](https://github.com/Maxim-Michau/IIS-Main/commit/2ec138f65d81de7e5cf2b32b70b9eb41057f6561) | Rewrote README status, run instructions, and development record. | Not recorded |
| 24 Nov | [569bda2](https://github.com/Maxim-Michau/IIS-Main/commit/569bda286ba2539181a874de770bc9d3d0ffb75a) | Routed synthetic ingestion through the real AI pipeline. | Not recorded |
| 24 Nov | [12d1cc4](https://github.com/Maxim-Michau/IIS-Main/commit/12d1cc4bbfce99f7fc765ccb78d066bd9c35ad73) | Added feedback-driven ML training through the pipeline factory. | Not recorded |
| 24 Nov | [7683f7a](https://github.com/Maxim-Michau/IIS-Main/commit/7683f7a14d8ae023c8a833641ed69f262e955bab) | Added grounded category and month Advisor chat. | Not recorded |
| 24 Nov | [afea3bf](https://github.com/Maxim-Michau/IIS-Main/commit/afea3bf18f60328af89a8b182152e505288f5498) | Persisted monthly budgets and insight actions. | Not recorded |
| 24 Nov | [aa2815c](https://github.com/Maxim-Michau/IIS-Main/commit/aa2815cb2fb00f1bac2573c8a0f4fb5be30d08f8) | Made Settings simulation and Inbox controls functional. | Not recorded |
| 24 Nov | [e9c424c](https://github.com/Maxim-Michau/IIS-Main/commit/e9c424ccafcd28b8c7f6f1e84d731bac59637a8d) | Measured feedback learning across a threshold matrix. | Not recorded |
| 24 Nov | [13e4a5e](https://github.com/Maxim-Michau/IIS-Main/commit/13e4a5ec0c14472bdc63ce8d1df5d1fd39486a09) | Fixed ML retraining after loading a persisted model. | Not recorded |
| 25 Nov | [0a5f1cc](https://github.com/Maxim-Michau/IIS-Main/commit/0a5f1cce0accf632edbaf32cb872d8bf6849b861) | Fixed type-aware clarification and learned rules. | Not recorded |
| 25 Nov | [be4d21f](https://github.com/Maxim-Michau/IIS-Main/commit/be4d21f9f254eb53a0b7c269fed925c93f5d6b21) | Added contextual and recurrence categorisers. | Not recorded |
| 25 Nov | [89fbebd](https://github.com/Maxim-Michau/IIS-Main/commit/89fbebd2ecdf62fca6f810346146059ebdd252db) | Grouped Inbox questions and recorded activity history. | Not recorded |
| 25 Nov | [04f95bd](https://github.com/Maxim-Michau/IIS-Main/commit/04f95bdfddc2f98cc08f3a1a0b1d23153ac19208) | Fixed Advisor monthly chart grouping. | Not recorded |
| 25 Nov | [a4f1b35](https://github.com/Maxim-Michau/IIS-Main/commit/a4f1b357037730c90877411666e811da1299d204) | Added recurring budgets and shared month selection. | Not recorded |
| 25 Nov | [e8c4bd5](https://github.com/Maxim-Michau/IIS-Main/commit/e8c4bd584cdd055102ac235f4286fde56b76fa0c) | Fixed the synthetic data window to a configured end date. | Not recorded |
| 25 Nov | [4d56733](https://github.com/Maxim-Michau/IIS-Main/commit/4d56733134643109a4658386fbacc23ccb7f0ee4) | Made evaluation type-aware and regenerated measured results. | Not recorded |
| 25 Nov | [232bc38](https://github.com/Maxim-Michau/IIS-Main/commit/232bc38de823e21a9be30642be02806e56f05ba4) | Removed README placeholders and redundant text. | Not recorded |

### Staged implementation and test-isolation record · 26 November 2026

| Stage | Commit | One-line change | Recorded test result |
|---|---|---|---|
| 1 · Question queue | [1dee180](https://github.com/Maxim-Michau/IIS-Main/commit/1dee18069fb665abb9e2f617d514f3412d3bc489) | Added question prioritisation, daily surfacing cap, and Inbox controls. | `python -m pytest -v`: 39 passed in 2.61s |
| 2 · Learning and undo | [83ac748](https://github.com/Maxim-Michau/IIS-Main/commit/83ac748792fc00e6ee0e5b3a51edea86e4ac9e3c) | Applied merchant-wide category feedback and reversible learning. | 42 passed in 2.65s |
| 3 · Categorisation cascade | [e7cda59](https://github.com/Maxim-Michau/IIS-Main/commit/e7cda5972967e709a2d54b2e2ef88225bdd240eb) | Added source-aware cascade and supporting context/recurrence signals. | 47 passed in 2.75s |
| 4 · Evaluation | [65c9ae0](https://github.com/Maxim-Michau/IIS-Main/commit/65c9ae00bbe40d721c964ce454807c44cc740cff) | Added time-held-out pipeline evaluation. | 48 passed in 3.44s; evaluation script generated report |
| 5 · Insights and budgets | [6b0d624](https://github.com/Maxim-Michau/IIS-Main/commit/6b0d6246a8868adf1376e50ff546c17da385fd13) | Added data-backed insights, persisted actions, and budget workflows. | 55 passed in 3.52s |
| 6 · Hardening | [30213ca](https://github.com/Maxim-Michau/IIS-Main/commit/30213caf73bbf6329e3c9d36aecb990ea6c85521) | Hardened Inbox, Settings, data generation, and batch lookups. | 61 passed in 3.89s |
| 7 · Test isolation | [e6a7a33](https://github.com/Maxim-Michau/IIS-Main/commit/e6a7a333d554dfe0860bacd3cc3fdd2b3635505b) | Added configurable database URLs and isolated AppTest flows. | 65 passed in 5.00s |
| 8 · Documentation | [ae72c94](https://github.com/Maxim-Michau/IIS-Main/commit/ae72c94c1768392046d6035aeed483158f0c882f), [547fc1e](https://github.com/Maxim-Michau/IIS-Main/commit/547fc1eee96da2673cb6867dfcd5bf49fe26db10) | Recorded the staged history and linked the documentation record. | 65 passed in 4.98s |
| README follow-up | [dd18de3](https://github.com/Maxim-Michau/IIS-Main/commit/dd18de3f9cee6eb73a6fd022a3942c2cbcba1f14) | Updated the README after the staged record. | Not recorded |
| README follow-up | [0c3b359](https://github.com/Maxim-Michau/IIS-Main/commit/0c3b359f7b985d196f60b20085b88eee314dece7) | Corrected the README before the December release pass. | Not recorded |

### Reviewed release pass · 19 December 2026

| Stage | Commit | One-line change | Recorded test result |
|---|---|---|---|
| 0 · Bootstrap | [aa015b0](https://github.com/Maxim-Michau/IIS-Main/commit/aa015b0de3a435a83f15b027a0748041e471857a) | Renamed configuration and added bootstrap. | 66 tests passed (commit subject; no duration recorded) |
| 1 · Core flows | [1bd6248](https://github.com/Maxim-Michau/IIS-Main/commit/1bd62481e1314d349f13c2152fee7e046e9f879f) | Fixed evaluation, learning, and Advisor flows. | 81 passed, 89 warnings in 6.19s |
| 2 · Design system | [206a5f1](https://github.com/Maxim-Michau/IIS-Main/commit/206a5f1449f726482b3e99669ff89b7a15b118e4) | Added shared fintech design system. | 84 passed, 89 warnings in 6.06s |
| 3 · Navigation | [7f1bd10](https://github.com/Maxim-Michau/IIS-Main/commit/7f1bd1008670faa111d4764ba82581d46b144ddc) | Added multipage navigation and first-run setup. | 84 passed, 206 warnings in 5.64s |
| 4 · Workflows | [a1825c2](https://github.com/Maxim-Michau/IIS-Main/commit/a1825c229341f27d0bf15533cf8ebe5b10eef8f7) | Polished dashboards and user workflows. | 93 passed, 220 warnings in 7.36s |
| 5 · Feedback | [40e5b1c](https://github.com/Maxim-Michau/IIS-Main/commit/40e5b1cc0b918570e2e2e96cd8b40691238cd56f) | Improved action feedback and cache invalidation. | 94 passed, 220 warnings in 9.77s |
| 6 · Quality gates | [58373ab](https://github.com/Maxim-Michau/IIS-Main/commit/58373ab88045af3de87d2c88d09f82f8286ce454) | Added quality gates and workflow coverage. | 98 passed, 220 warnings in 13.36s |
| 7 · Evidence | [2aac043](https://github.com/Maxim-Michau/IIS-Main/commit/2aac0437bedb657ef20fbef09208338d687609f9) | Documented evaluation and release evidence. | 99 passed, 220 warnings in 29.33s |

### Review fixes · 20 December 2026

| Stage | Commit | One-line change | Recorded test result |
|---|---|---|---|
| A · Evaluation | [377d863](https://github.com/Maxim-Michau/IIS-Main/commit/377d8631f5dc463c38da1d5abc708dab0c16166b) | Made evaluation deterministic and added unseen-merchant, confidence, question, MCC, and multi-seed metrics. | 102 passed, 1 warning in 19.63s |
| B · Core logic | [13bf3c2](https://github.com/Maxim-Michau/IIS-Main/commit/13bf3c26b27de549f4317dc73a2b280b6fff18f6) | Fixed spend comparisons, answer counts, scenarios, ML training/reset, and Settings state. | 114 passed, 1 warning in 18.54s |
| C · Streamlit behavior | [fdafb6c](https://github.com/Maxim-Michau/IIS-Main/commit/fdafb6ca306db7399da7bbc07677c74c34dfed22) | Fixed dialogs, navigation, flash messages, insights, question release, and transaction caching. | 124 passed, 1 warning in 18.09s |
| D · Transactions and charts | [ac86e86](https://github.com/Maxim-Michau/IIS-Main/commit/ac86e8608f83239c3ddcd9d0bca76be0594a277b) | Fixed confidence display, correction pagination, hover formats, null statuses, and Advisor failure history; removed unused chart helpers. | 129 passed, 1 warning in 22.46s |
| E · Packaging and CI | [ed7ee88](https://github.com/Maxim-Michau/IIS-Main/commit/ed7ee887bd3eab0ba65c851e854828171a3c4d42) | Packaged JSON rules, added Python 3.11/3.13 Windows/Linux CI gates, and enabled Ruff import/bugbear rules. | 133 passed in 21.72s |

This README is the Stage F documentation change; its final full-suite summary is recorded in the corresponding commit message.

## AI assistance

Copilot generated implementation and documentation changes from user-supplied stage requirements. For the November 24–26 and December 19 passes, the original prompt transcripts and post-generation review notes are not present in the repository; the historical record above uses commit scopes and recorded test output only. No manual checks are inferred for those commits.

| Stage | Asked of Copilot | Produced and changed/rejected after review | How it was checked |
|---|---|---|---|
| A | Make the evaluation reproducible, less circular, and able to measure confidence, questions, MCC, and unseen merchants. | Added fixed dates/seeds and regenerated evidence. Kept context/recurrence supporting-only because the results showed no unseen-merchant accuracy gain; MCC changed confidence but not the threshold decisions. | `tests/test_evaluation.py`; repeated evaluation output; 102-test full-suite run. |
| B | Fix KPI comparison, Inbox answers, simulation scenarios, training reasons, model reset, and stale Settings controls. | Implemented the service/UI fixes; did not promote context to a label source because Stage A supplied no evidence for that change. | Focused service and `AppTest` coverage in `tests/test_budgets.py`, `tests/test_clarification.py`, `tests/test_ml.py`, `tests/test_sources.py`, and `tests/test_streamlit.py`; 114-test full-suite run. |
| C | Fix dialog close/reopen behavior, dashboard date controls, empty navigation, duplicate feedback, insights, question release, and repeated transaction loads. | Removed the unused `confirm_dialog`; used direct dialog calls and button callbacks without a persistent open flag; used a radio control for quick ranges after the segmented control conflicted with AppTest. | `tests/test_streamlit.py`, `tests/test_ui_components.py`, and `tests/test_clarification.py`; synthetic AppTest walkthrough and captured render timings; 124-test full-suite run. |
| D | Fix confidence percentages, correction-table scale, chart hover values, nullable statuses, dead chart helpers, and failed Advisor history. | Converted confidence to percent, paged correction rows, set chart-specific hover templates, deleted `ui/charts.py`, and only persisted paired Advisor turns after a successful answer. | `tests/test_dashboard_charts.py`, `tests/test_advisor.py`, and `tests/test_streamlit.py`; 129-test full-suite run. |
| E | Include package JSON in wheels, enforce CI quality gates on Windows/Linux and Python 3.11/3.13, expand Ruff, and audit warnings. | Added package data, artifact guard and CI steps; sorted imports and made zip behavior explicit. The only observed warnings were third-party; exact filters are in `pytest.ini`. | `tests/test_quality_gates.py`, `ruff check .`, artifact guard, and `python -m pytest -W default -q`; 133-test full-suite run. |
| F | Put a script-generated prose count near the title and restore evidence without inventing results. | Added the word-count utility and test; linked available commits and marked missing historical test records as not recorded. The reserved human-author paragraph below is unchanged. | `tests/test_readme_wordcount.py` and final `python -m pytest -v`; no manual browser or Windows session is claimed. |

## Known limitations and verification

- Evaluation uses synthetic transactions, generated merchant patterns, and three fixed seeds; it is not evidence of real-bank accuracy.
- The initial November commits do not contain individual pytest summaries. Those cells are explicitly marked **Not recorded**; milestone results use the earlier committed development record.
- The local verification environment is Linux with Python 3.12. The updated CI matrix covers Python 3.11 and 3.13 on Linux and Windows, but these combinations were not run locally during this pass.
- A `-W default` audit found an `AltairDeprecationWarning` from Streamlit's Vega chart integration using Altair 5.5's deprecated theme API; the exact message is filtered in `pytest.ini`. A separate `ResourceWarning` from Python `tempfile.py` reports Streamlit AppTest's module-level `TemporaryDirectory` being implicitly cleaned at interpreter shutdown; its exact message pattern is also configured there and it appears after pytest's summary.
- With `EXPENSE_AI_DEBUG_TIMINGS=true`, one full synthetic AppTest traversal logged Dashboard 0.121s, Inbox 0.150s, Transactions 0.046s, Advisor 0.001s, Budgets 0.125s, and Settings 0.018s. These are single-run render timings, not a benchmark.

**Not verified**

- Manual browser review on Windows (or another desktop browser).
- Real Anthropic/LLM calls.
- Local Python 3.11 and 3.13 runs; those are configured in CI but were not executed here.

## Screenshots and personal checks

Screenshot filenames and capture instructions are listed in [`scripts/capture_screenshots.md`](scripts/capture_screenshots.md). The screenshots are intentionally not fabricated or included.

**Personal checks and changes:** [This paragraph is reserved for the human author.]
