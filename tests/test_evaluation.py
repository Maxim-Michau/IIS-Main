"""Tests for type-correct simulated-user answers and daily question caps."""

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from expense_ai.ai.clarification import ClarificationEngine
from expense_ai.models.transaction import Transaction
from expense_ai.storage.database import questions_table
from scripts.simulate_user import simulated_answer
from scripts.simulate_user import run_simulation
from scripts.simulate_user import run_time_holdout
from expense_ai.ai.pipeline import CategorisationPipeline
from expense_ai.ai.categorisers.context import ContextCategoriser
from expense_ai.ai.categorisers.rule import RuleCategoriser
from expense_ai.ai.categorisers.fuzzy import FuzzyMerchantCategoriser
from expense_ai.ai.categorisers.recurrence import RecurrenceDetector
from expense_ai.ai.categorisers.base import Categoriser
from expense_ai.sources.synthetic import SyntheticBankSource
from scripts.evaluate import ABLATIONS, evaluate, render_report
from expense_config import settings


def test_simulated_user_answers_only_matching_question_types() -> None:
    transaction = Transaction(
        None, datetime(2026, 11, 25), 25.0, "TESCO", "Tesco", "Birmingham"
    )

    assert simulated_answer("CATEGORY", transaction, "Groceries") == "Groceries"
    assert simulated_answer("LOCATION", transaction, "Groceries") == "Birmingham"
    assert simulated_answer("RECURRING", transaction, "Groceries") == "No"
    assert simulated_answer("EXTRA_INFO", transaction, "Groceries") == "One-off"


def test_daily_cap_counts_answered_questions(engine) -> None:
    now = datetime(2026, 11, 25, 12)
    clarification = ClarificationEngine(
        engine, max_questions_per_day=1, clock=lambda: now
    )
    first = Transaction(None, now, 10.0, "Tesco", "Tesco", "Birmingham")
    first.id = 1
    clarification._create_question(first, "CATEGORY", "Category?", ["Groceries"])
    assert clarification.release_questions() == 1
    with Session(engine) as session:
        question_id = session.execute(select(questions_table.c.id)).scalar_one()

    clarification.answer_question(question_id, "Groceries")
    second = Transaction(None, now, 10.0, "Aldi", "Aldi", "Birmingham")
    second.id = 2
    clarification._create_question(second, "CATEGORY", "Category?", ["Groceries"])

    assert clarification.daily_question_count() == 2
    assert clarification.daily_pending_count() == 0
    with Session(engine) as session:
        statuses = [
            row.status for row in session.execute(
                select(questions_table.c.status).order_by(questions_table.c.id)
            ).all()
        ]
    assert statuses == ["ANSWERED", "QUEUED"]


def test_simulation_uses_weekly_holdout_metrics_and_queue() -> None:
    """The app-path simulation reports early/held-out accuracy and queue backlog."""
    measured = run_simulation(
        months=2,
        end_date=date(2026, 6, 30),
        pipeline_stage="rules",
        apply_feedback=True,
    )

    assert measured["week_1_2_accuracy"] >= 0.0
    assert measured["week_5_plus_transactions"] > 0
    assert measured["category_questions_per_week"] >= 0.0
    assert measured["daily_question_cap"] == 5
    assert measured["queued_backlog"] >= 0


def test_mcc_ablation_changes_a_crafted_prediction() -> None:
    """Removing MCC changes a prediction when no merchant rule is available."""
    transaction = Transaction(
        None, datetime(2026, 6, 1, 12), 14.0, "UNKNOWN CAFE", "Unknown Cafe",
        "Birmingham", mcc="5812",
    )
    with_mcc = CategorisationPipeline([
        RuleCategoriser(), ContextCategoriser(),
    ]).categorise(transaction)
    transaction.mcc = None
    without_mcc = CategorisationPipeline([
        RuleCategoriser(), ContextCategoriser(),
    ]).categorise(transaction)

    assert with_mcc.category == "Eating Out"
    assert without_mcc.category == "Other"
    assert with_mcc.confidence_score != without_mcc.confidence_score


def test_evaluation_uses_a_fixed_end_date() -> None:
    assert settings.EVALUATION_END_DATE == date(2026, 6, 30)


def test_mcc_ablation_records_distinct_inputs_and_unseen_metrics() -> None:
    with_mcc = run_time_holdout(
        months=2, end_date=date(2026, 6, 30), pipeline_stage="context",
        with_mcc=True, apply_feedback=False,
    )
    without_mcc = run_time_holdout(
        months=2, end_date=date(2026, 6, 30), pipeline_stage="context",
        with_mcc=False, apply_feedback=False,
    )

    assert any(value is not None for value in with_mcc["heldout_mcc_inputs"])
    assert set(without_mcc["heldout_mcc_inputs"]) == {None}
    assert with_mcc["unknown_merchant_rows"] > 0
    for metric in (
        "auto_accept_rate", "ask_rate", "auto_accept_precision",
        "mean_confidence_correct", "mean_confidence_wrong",
    ):
        assert metric in with_mcc


def test_evaluation_report_is_reproducible_for_a_fixed_seed(monkeypatch) -> None:
    calls = []

    def fixed_holdout(**kwargs):
        calls.append(kwargs)
        return {
            "seed": kwargs["seed"],
            "date_start": "2026-01-01",
            "date_end": "2026-06-30",
            "split_date": "2026-05-01",
            "training_rows": 10,
            "heldout_rows": 5,
            "overall_accuracy": 0.8,
            "auto_accept_rate": 0.4,
            "ask_rate": 0.6,
            "auto_accept_precision": 0.9,
            "mean_confidence_correct": 0.8,
            "mean_confidence_wrong": 0.3,
            "known_merchant_accuracy": 0.9,
            "known_merchant_rows": 4,
            "unseen_merchant_accuracy": 0.4,
            "unseen_merchant_rows": 1,
            "unknown_merchant_accuracy": 0.4,
            "unknown_merchant_rows": 2,
            "ask_count": 3,
            "pending_backlog": 2,
            "queued_backlog": 1,
            "answers_applied": 3,
            "feedback_drained": True,
            "per_method": {"RULE": {
                "transactions": 5, "correct": 4, "accuracy": 0.8,
            }},
        }

    monkeypatch.setattr("scripts.evaluate.run_time_holdout", fixed_holdout)
    first = render_report(evaluate(seeds=(7,)))
    second = render_report(evaluate(seeds=(7,)))
    assert calls
    assert all(call["end_date"] == date(2026, 6, 30) for call in calls)
    assert first.encode("utf-8") == second.encode("utf-8")


def test_pipeline_short_circuit_matches_full_synthetic_cascade() -> None:
    """Skipping DB-backed signals after decisive rules preserves categories."""
    class FullCascadeProxy(Categoriser):
        def __init__(self, delegate):
            self.delegate = delegate

        def categorise(self, transaction):
            return self.delegate.categorise(transaction)

    transactions = list(SyntheticBankSource(
        seed=7, months=2, end_date=date(2026, 6, 30)
    ).fetch_transactions())
    actual = CategorisationPipeline([
        RuleCategoriser(),
        FuzzyMerchantCategoriser(),
        ContextCategoriser(),
        RecurrenceDetector(),
    ])
    reference = CategorisationPipeline([
        RuleCategoriser(),
        FuzzyMerchantCategoriser(),
        FullCascadeProxy(ContextCategoriser()),
        FullCascadeProxy(RecurrenceDetector()),
    ])

    actual_categories = [
        actual.categorise(transaction).category for transaction in transactions
    ]
    reference_categories = [
        reference.categorise(transaction).category for transaction in transactions
    ]

    assert actual_categories == reference_categories


def test_time_holdout_has_no_leakage_and_feedback_drains() -> None:
    """Held-out IDs never enter training, while simulated answers drain its queue."""
    measured = run_time_holdout(
        months=2,
        end_date=date(2026, 6, 30),
        pipeline_stage="context",
        apply_feedback=True,
    )
    training_ids = set(measured["training_input_ids"])
    heldout_ids = set(measured["heldout_transaction_ids"])
    answer_ids = set(measured["learned_rule_transaction_ids"])
    answer_rules = set(measured["training_answer_rules"])
    learned_rules = {
        (rule["pattern"], rule["category"])
        for rule in measured["learned_rules"]
        if rule["origin"] == "LEARNED"
    }

    assert training_ids.isdisjoint(heldout_ids)
    assert answer_ids <= training_ids
    assert learned_rules <= answer_rules
    assert measured["answers_applied"] > 0
    assert measured["feedback_drained"] is True
    assert measured["pending_backlog"] == 0
    assert measured["queued_backlog"] == 0
    assert measured["heldout_rows"] > 0
    assert "RULE" in measured["per_method"]


def test_evaluation_report_groups_all_ablation_rows_before_method_details() -> None:
    """Keep summary comparisons together before the per-method tables."""
    ablations = {}
    for stage, label in ABLATIONS:
        for with_mcc in (True, False):
            key = f"{stage}_{'with_mcc' if with_mcc else 'without_mcc'}"
            ablations[key] = {
                "label": label,
                "training_rows": 10,
                "heldout_rows": 5,
                "overall_accuracy": 0.8,
                "overall_accuracy_min": 0.8,
                "overall_accuracy_max": 0.8,
                "auto_accept_rate": 0.4,
                "auto_accept_rate_min": 0.4,
                "auto_accept_rate_max": 0.4,
                "ask_rate": 0.6,
                "ask_rate_min": 0.6,
                "ask_rate_max": 0.6,
                "auto_accept_precision": 0.9,
                "auto_accept_precision_min": 0.9,
                "auto_accept_precision_max": 0.9,
                "mean_confidence_correct": 0.8,
                "mean_confidence_correct_min": 0.8,
                "mean_confidence_correct_max": 0.8,
                "mean_confidence_wrong": 0.3,
                "mean_confidence_wrong_min": 0.3,
                "mean_confidence_wrong_max": 0.3,
                "known_merchant_accuracy": 0.9,
                "known_merchant_accuracy_min": 0.9,
                "known_merchant_accuracy_max": 0.9,
                "unseen_merchant_accuracy": 0.4,
                "unseen_merchant_accuracy_min": 0.4,
                "unseen_merchant_accuracy_max": 0.4,
                "unknown_merchant_accuracy": 0.4,
                "unknown_merchant_accuracy_min": 0.4,
                "unknown_merchant_accuracy_max": 0.4,
                "known_merchant_rows": 4,
                "unseen_merchant_rows": 1,
                "unknown_merchant_rows": 2,
                "questions_delta_vs_rules_only": 0,
                "pending_backlog": 2,
                "queued_backlog": 1,
                "per_method": {"RULE": {
                    "transactions": 5, "correct": 4, "accuracy": 0.8,
                }},
            }
    report = render_report({
        "seeds": (7,),
        "date_start": "2025-07-01",
        "date_end": "2025-12-31",
        "split_date": "2025-11-01",
        "ablations": ablations,
        "feedback_comparison": {
            "with_feedback": 0.9,
            "without_feedback": 0.8,
            "without_feedback_queued_backlog": 1,
            "without_feedback_pending_backlog": 2,
            "with_feedback_pending_backlog": 0,
            "with_feedback_queued_backlog": 0,
            "answers_applied": 3,
            "feedback_drained": True,
        },
    })
    summary = report.split("## Known and unseen merchants")[0]
    method_results = report.split("## Per-method results")[1]
    assert summary.count("| Rules") == len(ABLATIONS) * 2
    assert method_results.count("· MCC") == len(ABLATIONS) * 2
