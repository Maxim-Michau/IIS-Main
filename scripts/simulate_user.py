"""Simulate app ingestion and type-correct feedback against seeded transactions."""

import random
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from expense_ai.ai.categorisers.rule import RuleCategoriser
from expense_ai.models.transaction import Transaction
from expense_ai.services.app_service import AppService
from expense_ai.services.pipeline_factory import build_pipeline
from expense_ai.sources.synthetic import SyntheticBankSource
from expense_ai.storage.database import metadata, questions_table

ABLATION_STAGES = {
    "rules": {"RuleCategoriser"},
    "fuzzy": {"RuleCategoriser", "FuzzyMerchantCategoriser"},
    "ml": {"RuleCategoriser", "FuzzyMerchantCategoriser", "MLCategoriser"},
    "context": {
        "RuleCategoriser",
        "FuzzyMerchantCategoriser",
        "MLCategoriser",
        "ContextCategoriser",
        "RecurrenceDetector",
    },
}


def accuracy(service: AppService) -> float:
    """Measure ingestion-time predictions against hidden synthetic labels."""
    labels = getattr(service, "_evaluation_labels", {})
    predictions = getattr(service, "_evaluation_predictions", {})
    if not labels:
        return 0.0
    return sum(
        predictions.get(transaction_id) == category
        for transaction_id, category in labels.items()
    ) / len(labels)


def simulated_answer(
    question_type: str,
    transaction: Transaction,
    true_category: str | None,
) -> str | None:
    """Return only type-compatible simulated answers; skip free-text details."""
    if question_type == "CATEGORY":
        return true_category
    if question_type == "LOCATION":
        return transaction.location or "Birmingham"
    if question_type == "RECURRING":
        return "No"
    if question_type == "EXTRA_INFO":
        return "One-off"
    return None


def run_time_holdout(
    months: int = 6,
    end_date: date | None = None,
    pipeline_stage: str = "context",
    with_mcc: bool = True,
    apply_feedback: bool = True,
    seed: int | None = None,
) -> dict[str, Any]:
    """Train only on the earlier time slice and score the later slice once."""
    from expense_config.settings import (
        AUTO_ACCEPT_THRESHOLD,
        EVALUATION_END_DATE,
        EVALUATION_SEED,
        EVALUATION_TRAIN_RATIO,
        EVALUATION_UNSEEN_MERCHANT_SHARE,
    )

    from expense_ai.storage.database import (
        feedback_table,
        merchant_rules_table,
        transactions_table,
    )

    fixed_end = end_date or EVALUATION_END_DATE
    evaluation_seed = EVALUATION_SEED if seed is None else seed
    all_transactions = sorted(
        SyntheticBankSource(
            seed=evaluation_seed, months=months, end_date=fixed_end
        ).fetch_transactions(),
        key=lambda item: item.timestamp,
    )
    dates = sorted({item.timestamp.date() for item in all_transactions})
    split_index = max(1, min(
        len(dates) - 1, int(len(dates) * EVALUATION_TRAIN_RATIO)
    ))
    split_date = dates[split_index]
    training = [item for item in all_transactions if item.timestamp.date() < split_date]
    heldout = [item for item in all_transactions if item.timestamp.date() >= split_date]
    if not training or not heldout:
        raise ValueError("The evaluation dataset must contain training and held-out rows.")

    training_merchants = {item.merchant_clean for item in training}
    unseen_merchants = {
        "Eating Out": ("SQ *ORBIT NOODLES", "Orbit Noodles"),
        "Shopping": ("PAYPAL *CEDAR SUPPLY", "Cedar Supply"),
        "Groceries": ("NORTHLINE MARKET 884", "Northline Market"),
        "Transport": ("RIDEHAIL CITY 804", "Ridehail City"),
        "Subscriptions": ("PIXEL STREAM PLUS", "Pixel Stream Plus"),
        "Education": ("SQ *MOSAIC WORKSHOP", "Mosaic Workshop"),
        "Health & Fitness": ("PAYPAL *MOTION STUDIO", "Motion Studio"),
    }
    unseen_rng = random.Random(evaluation_seed + 104729)
    eligible = [
        index for index, item in enumerate(heldout)
        if item.true_category in unseen_merchants
    ]
    unseen_count = round(len(heldout) * EVALUATION_UNSEEN_MERCHANT_SHARE)
    unseen_indexes = set(unseen_rng.sample(eligible, min(unseen_count, len(eligible))))
    for index in unseen_indexes:
        item = heldout[index]
        item.merchant_raw, item.merchant_clean = unseen_merchants[item.true_category]

    source_ids = {id(item): index for index, item in enumerate(all_transactions, 1)}
    if not with_mcc:
        for item in all_transactions:
            item.mcc = None

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata.create_all(engine)
    with tempfile.TemporaryDirectory() as model_dir:
        model_path = Path(model_dir) / "categoriser.joblib"
        pipeline_settings = SimpleNamespace(
            MODEL_PATH=model_path,
            USE_LLM=False,
        )
        pipeline = build_pipeline(pipeline_settings)
        allowed = ABLATION_STAGES[pipeline_stage]
        pipeline.categorisers = [
            item for item in pipeline.categorisers
            if item.__class__.__name__ in allowed
        ]
        service = AppService(
            engine,
            pipeline,
            model_path=model_path,
            enable_ml_training="MLCategoriser" in allowed,
        )
        training_ids: set[int] = set()
        db_to_source_id: dict[int, int] = {}
        labels_by_db_id: dict[int, str] = {}
        answers_applied = 0
        training_dates: dict[date, list[Transaction]] = defaultdict(list)
        for item in training:
            training_dates[item.timestamp.date()].append(item)

        def answer_available_questions() -> int:
            nonlocal answers_applied
            answered = 0
            processed: set[tuple[str, str]] = set()
            for question in service.get_pending_questions():
                transaction = service.repository.get(question["transaction_id"])
                if transaction is None:
                    continue
                key = (transaction.merchant_clean, question["question_type"])
                if key in processed:
                    continue
                answer = simulated_answer(
                    question["question_type"],
                    transaction,
                    labels_by_db_id.get(transaction.id),
                )
                if answer is not None and service.answer_question(
                    int(question["id"]), answer
                ):
                    processed.add(key)
                    answered += 1
            answers_applied += answered
            return answered

        for current_day, batch in sorted(training_dates.items()):
            service.clarification.clock = lambda day=current_day: datetime.combine(
                day, datetime.min.time()
            )
            labels = [item.true_category for item in batch]
            ingested = service.ingest_all(batch)
            for saved, truth in zip(ingested, labels, strict=True):
                if saved.id is None:
                    continue
                source_id = source_ids[id(saved)]
                training_ids.add(source_id)
                db_to_source_id[saved.id] = source_id
                if truth is not None:
                    labels_by_db_id[saved.id] = truth
            if apply_feedback:
                answer_available_questions()

        if apply_feedback:
            while service.get_queued_question_count():
                if service.release_next_question_batch() == 0:
                    break
                if answer_available_questions() == 0:
                    break

        per_method: dict[str, dict[str, int | float | None]] = {
            name: {"transactions": 0, "correct": 0, "accuracy": None}
            for name in ("RULE", "LEARNED", "FUZZY", "ML", "CONTEXT", "RECURRENCE", "LLM")
        }
        confidences_correct: list[float] = []
        confidences_wrong: list[float] = []
        auto_correct = 0
        auto_count = 0
        ask_count = 0
        overall_correct = 0
        known_correct = known_count = 0
        unseen_correct = unseen_total = 0
        unknown_correct = unknown_total = 0
        unknown_rule = RuleCategoriser().rules
        for transaction in heldout:
            truth = transaction.true_category
            prediction = pipeline.categorise(transaction)
            correct = prediction.category == truth
            overall_correct += int(correct)
            method = prediction.method
            if method in per_method:
                bucket = per_method[method]
                bucket["transactions"] = int(bucket["transactions"]) + 1
                bucket["correct"] = int(bucket["correct"]) + int(correct)
            else:
                bucket = per_method["CONTEXT"]
                bucket["transactions"] = int(bucket["transactions"]) + 1
                bucket["correct"] = int(bucket["correct"]) + int(correct)
            confidence = prediction.confidence_score
            if correct:
                confidences_correct.append(confidence)
            else:
                confidences_wrong.append(confidence)
            if confidence >= AUTO_ACCEPT_THRESHOLD:
                auto_count += 1
                auto_correct += int(correct)
            else:
                ask_count += 1
            is_unseen = transaction.merchant_clean not in training_merchants
            if is_unseen:
                unseen_total += 1
                unseen_correct += int(correct)
            else:
                known_count += 1
                known_correct += int(correct)
            is_unknown_merchant = not any(
                RuleCategoriser._matches(
                    transaction.merchant_clean.casefold(), pattern
                )
                for pattern in unknown_rule
            )
            if is_unknown_merchant:
                unknown_total += 1
                unknown_correct += int(correct)
        for bucket in per_method.values():
            count = int(bucket["transactions"])
            if count:
                bucket["accuracy"] = int(bucket["correct"]) / count

        with Session(engine) as session:
            feedback_rows = session.execute(select(
                feedback_table.c.transaction_id,
                feedback_table.c.merchant_clean,
                feedback_table.c.chosen_category,
            )).all()
            training_feedback_ids = {
                db_to_source_id[row.transaction_id]
                for row in feedback_rows
                if row.transaction_id in db_to_source_id
            }
            learned_rules = [
                dict(row) for row in session.execute(
                    select(merchant_rules_table)
                ).mappings().all()
            ]
            learned_rule_transaction_ids = set(training_feedback_ids)
            training_row_count = int(session.execute(
                select(func.count()).select_from(transactions_table)
            ).scalar_one())
        heldout_source_ids = {source_ids[id(item)] for item in heldout}
        return {
            "pipeline_stage": pipeline_stage,
            "with_mcc": with_mcc,
            "apply_feedback": apply_feedback,
            "seed": evaluation_seed,
            "date_start": all_transactions[0].timestamp.date().isoformat(),
            "date_end": all_transactions[-1].timestamp.date().isoformat(),
            "split_date": split_date.isoformat(),
            "training_rows": training_row_count,
            "heldout_rows": len(heldout),
            "overall_accuracy": overall_correct / len(heldout),
            "auto_accept_rate": auto_count / len(heldout),
            "ask_rate": ask_count / len(heldout),
            "auto_accept_precision": (
                auto_correct / auto_count if auto_count else None
            ),
            "mean_confidence_correct": (
                sum(confidences_correct) / len(confidences_correct)
                if confidences_correct else None
            ),
            "mean_confidence_wrong": (
                sum(confidences_wrong) / len(confidences_wrong)
                if confidences_wrong else None
            ),
            "known_merchant_accuracy": (
                known_correct / known_count if known_count else None
            ),
            "known_merchant_rows": known_count,
            "unseen_merchant_accuracy": (
                unseen_correct / unseen_total if unseen_total else None
            ),
            "unseen_merchant_rows": unseen_total,
            "unknown_merchant_accuracy": (
                unknown_correct / unknown_total if unknown_total else None
            ),
            "unknown_merchant_rows": unknown_total,
            "ask_count": ask_count,
            "heldout_mcc_inputs": tuple(item.mcc for item in heldout),
            "per_method": per_method,
            "training_input_ids": sorted(training_ids),
            "heldout_transaction_ids": sorted(heldout_source_ids),
            "training_feedback_ids": sorted(training_feedback_ids),
            "learned_rule_transaction_ids": sorted(learned_rule_transaction_ids),
            "learned_rules": learned_rules,
            "training_answer_rules": sorted({
                (row.merchant_clean, row.chosen_category)
                for row in feedback_rows
                if row.transaction_id in db_to_source_id
            }),
            "answers_applied": answers_applied,
            "queued_backlog": service.get_queued_question_count(),
            "pending_backlog": len(service.get_pending_questions()),
            "feedback_drained": (
                service.get_queued_question_count() == 0
                and len(service.get_pending_questions()) == 0
            ),
        }


def run_simulation(
    auto_threshold: float = 0.85,
    ask_threshold: float = 0.50,
    question_cap: int = 5,
    months: int = 6,
    end_date: date | None = None,
    pipeline_stage: str = "context",
    with_mcc: bool = True,
    apply_feedback: bool = True,
) -> dict[str, Any]:
    """Run chronological app ingestion with a deterministic simulated clock."""
    fixed_end = end_date or date.today()
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata.create_all(engine)

    with tempfile.TemporaryDirectory() as model_dir:
        model_path = Path(model_dir) / "categoriser.joblib"
        pipeline_settings = SimpleNamespace(
            MODEL_PATH=model_path,
            USE_LLM=False,
            ASK_THRESHOLD=ask_threshold,
        )
        pipeline = build_pipeline(pipeline_settings)
        allowed = ABLATION_STAGES[pipeline_stage]
        pipeline.categorisers = [
            categoriser for categoriser in pipeline.categorisers
            if categoriser.__class__.__name__ in allowed
        ]
        service = AppService(
            engine,
            pipeline,
            model_path=model_path,
            enable_ml_training="MLCategoriser" in allowed,
        )
        service.configure_clarification(
            auto_threshold, ask_threshold, question_cap
        )

        source_transactions = list(SyntheticBankSource(
            seed=7, months=months, end_date=fixed_end
        ).fetch_transactions())
        if not with_mcc:
            for transaction in source_transactions:
                transaction.mcc = None
        grouped_by_day: dict[date, list[Transaction]] = defaultdict(list)
        for transaction in source_transactions:
            grouped_by_day[transaction.timestamp.date()].append(transaction)

        start_day = min(grouped_by_day)
        total_days = (fixed_end - start_day).days + 1
        week_count = (total_days + 6) // 7
        weekly: list[dict[str, Any]] = [
            {
                "week": index + 1,
                "week_start": (start_day + timedelta(days=index * 7)).isoformat(),
                "category_questions": 0,
                "all_questions": 0,
                "answers": 0,
                "queued_backlog": 0,
                "pending_backlog": 0,
                "accuracy": 0.0,
                "transactions": 0,
            }
            for index in range(week_count)
        ]
        labels_by_id: dict[int, str] = {}
        predictions_by_id: dict[int, str] = {}
        simulation_time = [datetime.combine(start_day, datetime.min.time())]

        for current_day in sorted(grouped_by_day):
            simulation_time[0] = datetime.combine(current_day, datetime.min.time())
            service.clarification.clock = lambda: simulation_time[0]
            source_batch = grouped_by_day[current_day]
            batch_labels = [transaction.true_category for transaction in source_batch]
            ingested = service.ingest_all(source_batch)
            week_index = min((current_day - start_day).days // 7, week_count - 1)
            for saved, true_category in zip(
                ingested, batch_labels, strict=True
            ):
                if saved.id is None or true_category is None:
                    continue
                labels_by_id[saved.id] = true_category
                predictions_by_id[saved.id] = saved.category
                weekly[week_index]["accuracy"] += saved.category == true_category
                weekly[week_index]["transactions"] += 1

            if apply_feedback:
                questions = service.get_pending_questions()
                answered_merchants: set[tuple[str, str]] = set()
                for question in questions:
                    transaction = service.repository.get(question["transaction_id"])
                    if transaction is None:
                        continue
                    group_key = (
                        transaction.merchant_clean, question["question_type"]
                    )
                    if group_key in answered_merchants:
                        continue
                    answer = simulated_answer(
                        question["question_type"],
                        transaction,
                        labels_by_id.get(transaction.id),
                    )
                    if answer is None:
                        continue
                    if service.answer_question(question["id"], answer):
                        answered_merchants.add(group_key)
                        weekly[week_index]["answers"] += 1

            weekly[week_index]["queued_backlog"] = (
                service.get_queued_question_count()
            )
            weekly[week_index]["pending_backlog"] = (
                len(service.get_pending_questions())
            )

        service._evaluation_labels = labels_by_id
        service._evaluation_predictions = predictions_by_id
        with Session(engine) as session:
            questions = session.execute(
                select(
                    questions_table.c.question_type,
                    questions_table.c.created_at,
                )
            ).all()
            queued_backlog = session.execute(
                select(questions_table.c.id).where(
                    questions_table.c.status == "QUEUED"
                )
            ).all()
            pending_backlog = session.execute(
                select(questions_table.c.id).where(
                    questions_table.c.status == "PENDING"
                )
            ).all()
        for question_type, created_at in questions:
            week_index = min(
                (created_at.date() - start_day).days // 7, week_count - 1
            )
            weekly[week_index]["all_questions"] += 1
            if question_type == "CATEGORY":
                weekly[week_index]["category_questions"] += 1

        accuracy_groups = {
            "weeks_1_2": [
                row for row in weekly if row["week"] <= 2
            ],
            "weeks_5_plus": [
                row for row in weekly if row["week"] >= 5
            ],
        }
        group_accuracy = {
            name: (
                sum(row["accuracy"] for row in rows)
                / sum(row["transactions"] for row in rows)
                if sum(row["transactions"] for row in rows) else 0.0
            )
            for name, rows in accuracy_groups.items()
        }
        return {
            "pipeline_stage": pipeline_stage,
            "with_mcc": with_mcc,
            "apply_feedback": apply_feedback,
            "accuracy": accuracy(service),
            "week_1_2_accuracy": group_accuracy["weeks_1_2"],
            "week_5_plus_accuracy": group_accuracy["weeks_5_plus"],
            "week_5_plus_transactions": sum(
                row["transactions"] for row in accuracy_groups["weeks_5_plus"]
            ),
            "category_questions_per_week": (
                sum(row["category_questions"] for row in weekly) / week_count
            ),
            "daily_question_cap": question_cap,
            "total_category_questions": sum(
                row["category_questions"] for row in weekly
            ),
            "queued_backlog": len(queued_backlog),
            "pending_backlog": len(pending_backlog),
            "weeks": week_count,
            "weekly": weekly,
        }
