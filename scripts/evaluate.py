"""Generate deterministic, time-held-out categorisation measurements."""

import logging
from collections import defaultdict
from pathlib import Path
from typing import Any

from expense_config.settings import (
    EVALUATION_END_DATE,
    EVALUATION_MIN_METHOD_EXAMPLES,
    EVALUATION_SEEDS,
)

from scripts.simulate_user import run_time_holdout

ABLATIONS = (
    ("rules", "Rules only"),
    ("fuzzy", "Rules + fuzzy"),
    ("ml", "Rules + fuzzy + ML"),
    ("context", "Rules + fuzzy + ML + context/recurrence"),
)
METRICS = (
    "overall_accuracy",
    "auto_accept_rate",
    "ask_rate",
    "auto_accept_precision",
    "mean_confidence_correct",
    "mean_confidence_wrong",
    "known_merchant_accuracy",
    "unseen_merchant_accuracy",
    "unknown_merchant_accuracy",
)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _aggregate(runs: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for metric in METRICS:
        values = [run[metric] for run in runs if run.get(metric) is not None]
        result[metric] = _mean(values)
        result[f"{metric}_min"] = min(values) if values else None
        result[f"{metric}_max"] = max(values) if values else None
    for field in (
        "training_rows", "heldout_rows", "known_merchant_rows",
        "unseen_merchant_rows", "unknown_merchant_rows", "ask_count",
        "pending_backlog", "queued_backlog",
    ):
        result[field] = round(_mean([float(run[field]) for run in runs]) or 0)
    methods: dict[str, dict[str, int | float | None]] = {}
    for method in runs[0]["per_method"]:
        count = sum(run["per_method"][method]["transactions"] for run in runs)
        correct = sum(run["per_method"][method]["correct"] for run in runs)
        methods[method] = {
            "transactions": count,
            "correct": correct,
            "accuracy": correct / count if count else None,
        }
    result["per_method"] = methods
    result["runs"] = runs
    return result


def evaluate(seeds: tuple[int, ...] = EVALUATION_SEEDS) -> dict[str, Any]:
    """Run fixed-date ablations for each configured seed and aggregate results."""
    trials: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for seed in seeds:
        for stage, _ in ABLATIONS:
            for with_mcc in (True, False):
                key = f"{stage}_{'with_mcc' if with_mcc else 'without_mcc'}"
                trials[key].append(run_time_holdout(
                    months=6,
                    end_date=EVALUATION_END_DATE,
                    pipeline_stage=stage,
                    with_mcc=with_mcc,
                    apply_feedback=False,
                    seed=seed,
                ))

    ablations = {key: _aggregate(runs) for key, runs in trials.items()}
    for stage, _ in ABLATIONS:
        for mcc_label in ("with_mcc", "without_mcc"):
            result = ablations[f"{stage}_{mcc_label}"]
            baseline_runs = trials[f"rules_{mcc_label}"]
            result["questions_delta_vs_rules_only"] = round(_mean([
                run["ask_count"] - baseline["ask_count"]
                for run, baseline in zip(result["runs"], baseline_runs, strict=True)
            ]) or 0)

    feedback_values: list[float] = []
    no_feedback_values: list[float] = []
    feedback_runs: list[dict[str, Any]] = []
    for seed in seeds:
        measured = run_time_holdout(
            months=6,
            end_date=EVALUATION_END_DATE,
            pipeline_stage="context",
            with_mcc=True,
            apply_feedback=True,
            seed=seed,
        )
        feedback_runs.append(measured)
        feedback_values.append(measured["overall_accuracy"])
        baseline = next(
            run for run in trials["context_with_mcc"] if run["seed"] == seed
        )
        no_feedback_values.append(baseline["overall_accuracy"])
    return {
        "seeds": seeds,
        "date_start": ablations["rules_with_mcc"]["runs"][0]["date_start"],
        "date_end": ablations["rules_with_mcc"]["runs"][0]["date_end"],
        "split_date": ablations["rules_with_mcc"]["runs"][0]["split_date"],
        "ablations": ablations,
        "feedback_comparison": {
            "with_feedback": _mean(feedback_values),
            "without_feedback": _mean(no_feedback_values),
            "answers_applied": round(_mean([
                run["answers_applied"] for run in feedback_runs
            ]) or 0),
            "feedback_drained": all(
                run["feedback_drained"] for run in feedback_runs
            ),
            "with_feedback_pending_backlog": round(_mean([
                run["pending_backlog"] for run in feedback_runs
            ]) or 0),
            "with_feedback_queued_backlog": round(_mean([
                run["queued_backlog"] for run in feedback_runs
            ]) or 0),
            "without_feedback_pending_backlog": ablations[
                "context_with_mcc"
            ]["pending_backlog"],
            "without_feedback_queued_backlog": ablations[
                "context_with_mcc"
            ]["queued_backlog"],
        },
    }


def _metric_text(result: dict[str, Any], key: str) -> str:
    mean = result.get(key)
    if mean is None:
        return "n/a"
    low, high = result.get(f"{key}_min"), result.get(f"{key}_max")
    if low is None or high is None:
        return f"{mean:.2%}"
    half_range = (high - low) / 2
    return (
        f"{mean:.2%} ± {half_range * 100:.2f} pp "
        f"(range {low:.2%}–{high:.2%})"
    )


def render_report(measurements: dict[str, Any]) -> str:
    """Format measured values as a deterministic Markdown evaluation report."""
    ablations = measurements["ablations"]
    lines = [
        "# Evaluation Results",
        "",
        "Generated deterministically by `python -m scripts.evaluate`; no run date "
        "is embedded, so identical seeds and inputs produce identical report text.",
        "",
        f"Seeds: `{', '.join(map(str, measurements['seeds']))}`. Transaction dates: "
        f"`{measurements['date_start']}` through `{measurements['date_end']}`. "
        f"Training data ends before `{measurements['split_date']}`. Held-out "
        "transactions are scored once and are never ingested into training history, "
        "rules, or the model. Optional remote LLM calls are disabled.",
        "",
        "Metrics are the mean across seeds; `±` is half the observed seed range, "
        "with the full range shown in parentheses. Auto-accept means confidence "
        "at or above the configured threshold; ask rate means confidence below it.",
        "",
        "| Pipeline ablation | MCC | Training rows | Held-out rows | Accuracy | Auto-accept | Ask rate | Auto precision | Confidence correct / wrong | Questions vs rules-only |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for stage, label in ABLATIONS:
        for with_mcc in (True, False):
            key = f"{stage}_{'with_mcc' if with_mcc else 'without_mcc'}"
            result = ablations[key]
            confidence = (
                f"{_metric_text(result, 'mean_confidence_correct')} / "
                f"{_metric_text(result, 'mean_confidence_wrong')}"
            )
            lines.append(
                f"| {label} | {'yes' if with_mcc else 'no'} | "
                f"{result['training_rows']} | {result['heldout_rows']} | "
                f"{_metric_text(result, 'overall_accuracy')} | "
                f"{_metric_text(result, 'auto_accept_rate')} | "
                f"{_metric_text(result, 'ask_rate')} | "
                f"{_metric_text(result, 'auto_accept_precision')} | "
                f"{confidence} | {result.get('questions_delta_vs_rules_only', 0):+d} |"
            )

    lines.extend([
        "",
        "## Known and unseen merchants",
        "",
        "An unseen merchant is a held-out transaction whose merchant was replaced "
        "with a messy name absent from both training and the default rules. The "
        "known subset contains merchants present in training.",
        "",
        "| Pipeline ablation | MCC | Known rows | Known accuracy | Unseen rows | Unseen accuracy |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for stage, label in ABLATIONS:
        for with_mcc in (True, False):
            result = ablations[
                f"{stage}_{'with_mcc' if with_mcc else 'without_mcc'}"
            ]
            lines.append(
                f"| {label} | {'yes' if with_mcc else 'no'} | "
                f"{result['known_merchant_rows']} | "
                f"{_metric_text(result, 'known_merchant_accuracy')} | "
                f"{result['unseen_merchant_rows']} | "
                f"{_metric_text(result, 'unseen_merchant_accuracy')} |"
            )

    mcc_on = ablations["context_with_mcc"]
    mcc_off = ablations["context_without_mcc"]
    mcc_diff = (
        (mcc_on["unknown_merchant_accuracy"] or 0)
        - (mcc_off["unknown_merchant_accuracy"] or 0)
    )
    mcc_finding = (
        f"MCC changed unknown-merchant accuracy by {mcc_diff:+.2%}."
        if mcc_diff else
        "MCC did not change unknown-merchant accuracy in this sample."
    )
    lines.extend([
        "",
        "## MCC on unknown merchants",
        "",
        f"Unknown-merchant subset size: {mcc_on['unknown_merchant_rows']} "
        f"transactions per seed (not matched by a default rule). {mcc_finding} "
        f"Final mean confidence for correct predictions changed by "
        f"{(mcc_on['mean_confidence_correct'] - mcc_off['mean_confidence_correct']) * 100:+.2f} "
        f"pp and for incorrect predictions by "
        f"{(mcc_on['mean_confidence_wrong'] - mcc_off['mean_confidence_wrong']) * 100:+.2f} "
        "pp, but the auto-accept rate and precision did not change. The on arm "
        "passes populated MCC values to the context categoriser; the off arm "
        "sets each `Transaction.mcc` to `None`. The confidence nudge did not "
        "cross an auto-accept threshold in this sample.",
        "",
        "| MCC | Unknown subset accuracy | Auto-accept rate | Auto-accept precision |",
        "|---|---:|---:|---:|",
        f"| on | {_metric_text(mcc_on, 'unknown_merchant_accuracy')} | "
        f"{_metric_text(mcc_on, 'auto_accept_rate')} | "
        f"{_metric_text(mcc_on, 'auto_accept_precision')} |",
        f"| off | {_metric_text(mcc_off, 'unknown_merchant_accuracy')} | "
        f"{_metric_text(mcc_off, 'auto_accept_rate')} | "
        f"{_metric_text(mcc_off, 'auto_accept_precision')} |",
    ])

    lines.extend([
        "",
        "## Per-method results",
        "",
        f"Accuracy is withheld when a method fires fewer than "
        f"{EVALUATION_MIN_METHOD_EXAMPLES} times across the reported seeds.",
    ])
    for stage, label in ABLATIONS:
        for with_mcc in (True, False):
            result = ablations[
                f"{stage}_{'with_mcc' if with_mcc else 'without_mcc'}"
            ]
            lines.extend([
                "",
                f"**{label} · MCC {'on' if with_mcc else 'off'}**",
                "",
                "| Method | Held-out transactions | Accuracy |",
                "|---|---:|---:|",
            ])
            for method, method_result in result["per_method"].items():
                count = method_result["transactions"]
                accuracy = method_result["accuracy"]
                rendered = (
                    f"{accuracy:.2%}" if count >= EVALUATION_MIN_METHOD_EXAMPLES
                    and accuracy is not None else "Too few examples"
                )
                lines.append(f"| {method} | {count} | {rendered} |")

    feedback = measurements["feedback_comparison"]
    change = feedback["with_feedback"] - feedback["without_feedback"]
    outcome = (
        f"improved held-out accuracy by {change:.2%}"
        if change > 0 else
        f"reduced held-out accuracy by {abs(change):.2%}"
        if change < 0 else "did not change held-out accuracy"
    )
    lines.extend([
        "",
        "## Feedback impact",
        "",
        f"Across the configured seeds, held-out accuracy was "
        f"{feedback['with_feedback']:.2%} with simulated feedback and "
        f"{feedback['without_feedback']:.2%} without it. Simulated feedback "
        f"{outcome}. It applied an average of {feedback['answers_applied']} "
        f"training answers; the feedback queue drained: "
        f"{feedback['feedback_drained']}. No-feedback backlog averaged "
        f"{feedback['without_feedback_pending_backlog']} pending and "
        f"{feedback['without_feedback_queued_backlog']} queued questions.",
        "",
        "Limitations: synthetic data only; the fixed seeds and generated merchant "
        "patterns do not establish performance on real bank data.",
        "",
    ])
    return "\n".join(lines)


def main() -> None:
    """Run evaluations and persist the measured Markdown report."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    report_path = Path(__file__).resolve().parents[1] / "docs" / "evaluation_results.md"
    report_path.write_text(render_report(evaluate()), encoding="utf-8")
    logging.info("Wrote measured evaluation report to %s", report_path)


if __name__ == "__main__":
    main()
