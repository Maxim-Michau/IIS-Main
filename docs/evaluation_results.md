# Evaluation Results

Generated deterministically by `python -m scripts.evaluate`; no run date is embedded, so identical seeds and inputs produce identical report text.

Seeds: `7, 11, 23`. Transaction dates: `2026-01-01` through `2026-06-30`. Training data ends before `2026-05-25`. Held-out transactions are scored once and are never ingested into training history, rules, or the model. Optional remote LLM calls are disabled.

Metrics are the mean across seeds; `±` is half the observed seed range, with the full range shown in parentheses. Auto-accept means confidence at or above the configured threshold; ask rate means confidence below it.

| Pipeline ablation | MCC | Training rows | Held-out rows | Accuracy | Auto-accept | Ask rate | Auto precision | Confidence correct / wrong | Questions vs rules-only |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Rules only | yes | 556 | 175 | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 35.81% ± 2.29 pp (range 33.14%–37.71%) | 100.00% ± 0.00 pp (range 100.00%–100.00%) | 95.00% ± 0.00 pp (range 95.00%–95.00%) / 20.00% ± 0.00 pp (range 20.00%–20.00%) | +0 |
| Rules only | no | 556 | 175 | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 35.81% ± 2.29 pp (range 33.14%–37.71%) | 100.00% ± 0.00 pp (range 100.00%–100.00%) | 95.00% ± 0.00 pp (range 95.00%–95.00%) / 20.00% ± 0.00 pp (range 20.00%–20.00%) | +0 |
| Rules + fuzzy | yes | 556 | 175 | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 35.81% ± 2.29 pp (range 33.14%–37.71%) | 100.00% ± 0.00 pp (range 100.00%–100.00%) | 95.00% ± 0.00 pp (range 95.00%–95.00%) / 20.00% ± 0.00 pp (range 20.00%–20.00%) | +0 |
| Rules + fuzzy | no | 556 | 175 | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 35.81% ± 2.29 pp (range 33.14%–37.71%) | 100.00% ± 0.00 pp (range 100.00%–100.00%) | 95.00% ± 0.00 pp (range 95.00%–95.00%) / 20.00% ± 0.00 pp (range 20.00%–20.00%) | +0 |
| Rules + fuzzy + ML | yes | 556 | 175 | 74.29% ± 1.71 pp (range 72.57%–76.00%) | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 35.81% ± 2.29 pp (range 33.14%–37.71%) | 100.00% ± 0.00 pp (range 100.00%–100.00%) | 85.90% ± 1.48 pp (range 84.13%–87.09%) / 31.16% ± 4.96 pp (range 27.35%–37.27%) | +0 |
| Rules + fuzzy + ML | no | 556 | 175 | 74.29% ± 1.71 pp (range 72.57%–76.00%) | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 35.81% ± 2.29 pp (range 33.14%–37.71%) | 100.00% ± 0.00 pp (range 100.00%–100.00%) | 85.90% ± 1.48 pp (range 84.13%–87.09%) / 31.16% ± 4.96 pp (range 27.35%–37.27%) | +0 |
| Rules + fuzzy + ML + context/recurrence | yes | 556 | 175 | 74.29% ± 1.71 pp (range 72.57%–76.00%) | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 35.81% ± 2.29 pp (range 33.14%–37.71%) | 100.00% ± 0.00 pp (range 100.00%–100.00%) | 85.98% ± 1.63 pp (range 84.05%–87.31%) / 29.53% ± 5.50 pp (range 25.27%–36.27%) | +0 |
| Rules + fuzzy + ML + context/recurrence | no | 556 | 175 | 74.29% ± 1.71 pp (range 72.57%–76.00%) | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 35.81% ± 2.29 pp (range 33.14%–37.71%) | 100.00% ± 0.00 pp (range 100.00%–100.00%) | 85.86% ± 1.48 pp (range 84.09%–87.05%) / 31.16% ± 4.96 pp (range 27.35%–37.27%) | +0 |

## Known and unseen merchants

An unseen merchant is a held-out transaction whose merchant was replaced with a messy name absent from both training and the default rules. The known subset contains merchants present in training.

| Pipeline ablation | MCC | Known rows | Known accuracy | Unseen rows | Unseen accuracy |
|---|---:|---:|---:|---:|---:|
| Rules only | yes | 140 | 80.24% ± 2.86 pp (range 77.86%–83.57%) | 35 | 0.00% ± 0.00 pp (range 0.00%–0.00%) |
| Rules only | no | 140 | 80.24% ± 2.86 pp (range 77.86%–83.57%) | 35 | 0.00% ± 0.00 pp (range 0.00%–0.00%) |
| Rules + fuzzy | yes | 140 | 80.24% ± 2.86 pp (range 77.86%–83.57%) | 35 | 0.00% ± 0.00 pp (range 0.00%–0.00%) |
| Rules + fuzzy | no | 140 | 80.24% ± 2.86 pp (range 77.86%–83.57%) | 35 | 0.00% ± 0.00 pp (range 0.00%–0.00%) |
| Rules + fuzzy + ML | yes | 140 | 84.76% ± 3.21 pp (range 82.14%–88.57%) | 35 | 32.38% ± 5.71 pp (range 25.71%–37.14%) |
| Rules + fuzzy + ML | no | 140 | 84.76% ± 3.21 pp (range 82.14%–88.57%) | 35 | 32.38% ± 5.71 pp (range 25.71%–37.14%) |
| Rules + fuzzy + ML + context/recurrence | yes | 140 | 84.76% ± 3.21 pp (range 82.14%–88.57%) | 35 | 32.38% ± 5.71 pp (range 25.71%–37.14%) |
| Rules + fuzzy + ML + context/recurrence | no | 140 | 84.76% ± 3.21 pp (range 82.14%–88.57%) | 35 | 32.38% ± 5.71 pp (range 25.71%–37.14%) |

## MCC on unknown merchants

Unknown-merchant subset size: 63 transactions per seed (not matched by a default rule). MCC did not change unknown-merchant accuracy in this sample. Final mean confidence for correct predictions changed by +0.11 pp and for incorrect predictions by -1.62 pp, but the auto-accept rate and precision did not change. The on arm passes populated MCC values to the context categoriser; the off arm sets each `Transaction.mcc` to `None`. The confidence nudge did not cross an auto-accept threshold in this sample.

| MCC | Unknown subset accuracy | Auto-accept rate | Auto-accept precision |
|---|---:|---:|---:|
| on | 28.13% ± 3.41 pp (range 25.00%–31.82%) | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 100.00% ± 0.00 pp (range 100.00%–100.00%) |
| off | 28.13% ± 3.41 pp (range 25.00%–31.82%) | 64.19% ± 2.29 pp (range 62.29%–66.86%) | 100.00% ± 0.00 pp (range 100.00%–100.00%) |

## Per-method results

Accuracy is withheld when a method fires fewer than 10 times across the reported seeds.

**Rules only · MCC on**

| Method | Held-out transactions | Accuracy |
|---|---:|---:|
| RULE | 525 | 64.19% |
| LEARNED | 0 | Too few examples |
| FUZZY | 0 | Too few examples |
| ML | 0 | Too few examples |
| CONTEXT | 0 | Too few examples |
| RECURRENCE | 0 | Too few examples |
| LLM | 0 | Too few examples |

**Rules only · MCC off**

| Method | Held-out transactions | Accuracy |
|---|---:|---:|
| RULE | 525 | 64.19% |
| LEARNED | 0 | Too few examples |
| FUZZY | 0 | Too few examples |
| ML | 0 | Too few examples |
| CONTEXT | 0 | Too few examples |
| RECURRENCE | 0 | Too few examples |
| LLM | 0 | Too few examples |

**Rules + fuzzy · MCC on**

| Method | Held-out transactions | Accuracy |
|---|---:|---:|
| RULE | 525 | 64.19% |
| LEARNED | 0 | Too few examples |
| FUZZY | 0 | Too few examples |
| ML | 0 | Too few examples |
| CONTEXT | 0 | Too few examples |
| RECURRENCE | 0 | Too few examples |
| LLM | 0 | Too few examples |

**Rules + fuzzy · MCC off**

| Method | Held-out transactions | Accuracy |
|---|---:|---:|
| RULE | 525 | 64.19% |
| LEARNED | 0 | Too few examples |
| FUZZY | 0 | Too few examples |
| ML | 0 | Too few examples |
| CONTEXT | 0 | Too few examples |
| RECURRENCE | 0 | Too few examples |
| LLM | 0 | Too few examples |

**Rules + fuzzy + ML · MCC on**

| Method | Held-out transactions | Accuracy |
|---|---:|---:|
| RULE | 337 | 100.00% |
| LEARNED | 0 | Too few examples |
| FUZZY | 0 | Too few examples |
| ML | 188 | 28.19% |
| CONTEXT | 0 | Too few examples |
| RECURRENCE | 0 | Too few examples |
| LLM | 0 | Too few examples |

**Rules + fuzzy + ML · MCC off**

| Method | Held-out transactions | Accuracy |
|---|---:|---:|
| RULE | 337 | 100.00% |
| LEARNED | 0 | Too few examples |
| FUZZY | 0 | Too few examples |
| ML | 188 | 28.19% |
| CONTEXT | 0 | Too few examples |
| RECURRENCE | 0 | Too few examples |
| LLM | 0 | Too few examples |

**Rules + fuzzy + ML + context/recurrence · MCC on**

| Method | Held-out transactions | Accuracy |
|---|---:|---:|
| RULE | 337 | 100.00% |
| LEARNED | 0 | Too few examples |
| FUZZY | 0 | Too few examples |
| ML | 188 | 28.19% |
| CONTEXT | 0 | Too few examples |
| RECURRENCE | 0 | Too few examples |
| LLM | 0 | Too few examples |

**Rules + fuzzy + ML + context/recurrence · MCC off**

| Method | Held-out transactions | Accuracy |
|---|---:|---:|
| RULE | 337 | 100.00% |
| LEARNED | 0 | Too few examples |
| FUZZY | 0 | Too few examples |
| ML | 188 | 28.19% |
| CONTEXT | 0 | Too few examples |
| RECURRENCE | 0 | Too few examples |
| LLM | 0 | Too few examples |

## Feedback impact

Across the configured seeds, held-out accuracy was 85.90% with simulated feedback and 74.29% without it. Simulated feedback improved held-out accuracy by 11.62%. It applied an average of 156 training answers; the feedback queue drained: True. No-feedback backlog averaged 275 pending and 0 queued questions.

Limitations: synthetic data only; the fixed seeds and generated merchant patterns do not establish performance on real bank data.
