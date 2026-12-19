# Screenshot capture guide

Run the app locally with synthetic demo data only. Capture the finished UI in a real browser after confirming that no personal data or API key is visible. Save the images in `docs/screenshots/` using these filenames; this repository intentionally does not include invented screenshots.

| Page/state | Expected filename | Capture |
|---|---|---|
| Dashboard | `dashboard.png` | Main KPIs, spending chart, and an insight card. |
| Inbox with a question | `inbox-question.png` | A synthetic merchant question with its confidence and answer controls. |
| Learned toast | `learned-toast.png` | The confirmation toast after answering, with the short-lived Undo action visible. |
| Advisor answer | `advisor-savings-answer.png` | A grounded “Where can I save?” response with its evidence. |
| Budgets over budget | `budgets-over-budget.png` | A synthetic category budget showing its over-budget status and amount. |
| Settings thresholds | `settings-thresholds.png` | The AI behaviour thresholds and the auto/ask/tentative distribution. |

Use the same synthetic demo database for these captures, and avoid showing terminal output that contains local paths or environment values.
