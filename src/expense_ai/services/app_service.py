"""Application facade used by the Streamlit UI."""

import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable

from expense_config import settings as app_settings
from expense_config.settings import (
    INBOX_SNOOZE_HOURS,
    MAX_LOCATION_LENGTH,
    MAX_NOTE_LENGTH,
    ML_MIN_CATEGORIES,
    ML_MIN_LABELLED_EXAMPLES,
    QUESTION_NOT_SURE_PRIORITY,
)
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from expense_ai.ai.pipeline import CategorisationPipeline
from expense_ai.models.categories import normalize_category_name, sanitize_user_text
from expense_ai.models.transaction import Transaction
from expense_ai.storage.database import (
    activity_log_table,
    budgets_table,
    feedback_table,
    insights_table,
    merchant_rules_table,
    questions_table,
    settings_table,
    transactions_table,
)
from expense_ai.storage.repository import TransactionRepository


@dataclass(frozen=True)
class TrainingResult:
    """Outcome and explanation for an optional ML training attempt."""

    trained: bool
    reason: str

    def __bool__(self) -> bool:
        return self.trained


class AppService:
    """Coordinate transaction ingestion and application queries."""

    def __init__(
        self,
        engine: Engine,
        pipeline: CategorisationPipeline,
        model_path: str | Path | None = None,
        enable_ml_training: bool = True,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """Initialise service dependencies."""
        self.repository = TransactionRepository(engine)
        self.pipeline = pipeline
        self.model_path = model_path
        self.enable_ml_training = enable_ml_training
        self.clock = clock or datetime.now
        from expense_ai.ai.clarification import ClarificationEngine
        self.clarification = ClarificationEngine(engine, clock=self.clock)
        from expense_ai.ai.categorisers.context import ContextCategoriser
        from expense_ai.ai.categorisers.fuzzy import FuzzyMerchantCategoriser
        from expense_ai.ai.categorisers.recurrence import RecurrenceDetector
        from expense_ai.ai.categorisers.rule import RuleCategoriser
        for categoriser in self.pipeline.categorisers:
            if isinstance(categoriser, (
                RuleCategoriser, ContextCategoriser, FuzzyMerchantCategoriser,
                RecurrenceDetector,
            )):
                categoriser.engine = engine
        saved = self.get_persisted_settings()
        self.configure_clarification(
            float(saved.get("auto_accept_threshold", app_settings.AUTO_ACCEPT_THRESHOLD)),
            float(saved.get("ask_threshold", app_settings.ASK_THRESHOLD)),
            int(saved.get("max_questions_per_day", app_settings.MAX_QUESTIONS_PER_DAY)),
            persist=False,
        )
        self.clarification.release_questions()
        self.llm_enabled = bool(
            saved.get(
                "use_llm",
                str(app_settings.USE_LLM).lower(),
            ).lower() == "true"
            and os.getenv("ANTHROPIC_API_KEY")
        )
        self.set_llm_enabled(self.llm_enabled, persist=False)

    def configure_clarification(self, auto_threshold: float, ask_threshold: float,
                                max_questions_per_day: int,
                                persist: bool = True) -> None:
        """Apply live thresholds to subsequent ingestion."""
        if not (
            0 <= ask_threshold < auto_threshold <= 1
            and type(max_questions_per_day) is int
            and max_questions_per_day >= 1
        ):
            raise ValueError(
                "Thresholds must satisfy 0 ≤ ask < auto ≤ 1 and the daily cap must be at least 1."
            )
        self.clarification.auto_threshold = auto_threshold
        self.clarification.ask_threshold = ask_threshold
        self.clarification.max_questions_per_day = max_questions_per_day
        if persist:
            self._save_settings({
                "auto_accept_threshold": str(auto_threshold),
                "ask_threshold": str(ask_threshold),
                "max_questions_per_day": str(max_questions_per_day),
            })

    def get_persisted_settings(self) -> dict[str, str]:
        """Return persisted application settings as key/value strings."""
        with Session(self.repository.engine) as session:
            rows = session.execute(select(settings_table)).mappings().all()
        return {str(row["key"]): str(row["value"]) for row in rows}

    def reset_settings_defaults(self) -> None:
        """Restore persisted clarification thresholds to configured defaults."""
        self.configure_clarification(
            app_settings.AUTO_ACCEPT_THRESHOLD,
            app_settings.ASK_THRESHOLD,
            app_settings.MAX_QUESTIONS_PER_DAY,
        )

    def set_llm_enabled(self, enabled: bool, persist: bool = True) -> None:
        """Enable optional LLM use only while an API key is configured."""
        from expense_ai.ai.categorisers.llm import LLMCategoriser

        if enabled and not os.getenv("ANTHROPIC_API_KEY"):
            raise ValueError("An Anthropic API key is required to enable the LLM.")
        llm = next(
            (item for item in self.pipeline.categorisers
             if isinstance(item, LLMCategoriser)),
            None,
        )
        if enabled:
            if llm is None:
                llm = LLMCategoriser(enabled=True)
                self.pipeline.categorisers.append(llm)
            else:
                llm.enabled = True
        elif llm is not None:
            llm.enabled = False
        self.llm_enabled = enabled
        if persist:
            self._save_settings({"use_llm": str(enabled).lower()})

    def test_llm_connection(self) -> None:
        """Make one minimal optional-provider request without exposing its key."""
        from expense_ai.ai.categorisers.llm import (
            LLMCategoriser,
            LLMConnectionError,
        )

        if not os.getenv("ANTHROPIC_API_KEY"):
            raise ValueError("Add ANTHROPIC_API_KEY to the local environment first.")
        llm = next(
            (item for item in self.pipeline.categorisers
             if isinstance(item, LLMCategoriser)),
            LLMCategoriser(enabled=True),
        )
        try:
            llm.test_connection()
        except Exception as error:
            raise LLMConnectionError("The provider connection test failed.") from error

    def _save_settings(self, values: dict[str, str]) -> None:
        """Persist a small group of application key/value settings."""
        with Session(self.repository.engine) as session:
            for key, value in values.items():
                result = session.execute(
                    settings_table.update().where(
                        settings_table.c.key == key
                    ).values(value=value)
                )
                if result.rowcount == 0:
                    session.execute(settings_table.insert().values(
                        key=key, value=value,
                    ))
            session.commit()

    def ingest(
        self, transaction: Transaction, release_questions: bool = True
    ) -> Transaction:
        """Categorise, clarify and persist one transaction."""
        prediction, options = self.pipeline.categorise_with_options(transaction)
        transaction.category = prediction.category
        transaction.confidence_score = prediction.confidence_score
        transaction.explanation = prediction.explanation
        transaction.method = prediction.method
        transaction.true_category = None
        saved = self.repository.add(transaction)
        clarification = self.clarification
        clarification.decide(saved, prediction, options, release=False)
        clarification.location_question(saved)
        clarification.extra_info_question(saved)
        clarification.recurring_question(saved)
        saved = self.repository.update(saved)
        if release_questions:
            clarification.release_questions()
        self.log_activity(
            saved.id,
            "AI_DECISION",
            f"Categorised {saved.merchant_clean} as {saved.category}.",
            method=saved.method,
            confidence=saved.confidence_score,
            explanation=saved.explanation,
        )
        return saved

    def ingest_all(self, transactions: Iterable[Transaction]) -> list[Transaction]:
        """Ingest a collection of transactions."""
        batch_cleanup = []
        for categoriser in self.pipeline.categorisers:
            begin_batch = getattr(categoriser, "begin_batch", None)
            if callable(begin_batch):
                begin_batch()
                end_batch = getattr(categoriser, "end_batch", None)
                if callable(end_batch):
                    batch_cleanup.append(end_batch)
        try:
            ingested = [
                self.ingest(transaction, release_questions=False)
                for transaction in transactions
            ]
        finally:
            for cleanup in batch_cleanup:
                cleanup()
        if self.enable_ml_training:
            self.train_ml_if_ready()
        self.clarification.release_questions()
        return ingested

    def get_transactions(self, limit: int | None = None) -> list[Transaction]:
        """List stored transactions."""
        return self.repository.list(limit)

    def get_pending_questions(self) -> list[object]:
        """Return simulated inbox questions."""
        with Session(self.repository.engine) as session:
            return [dict(row) for row in session.execute(
                select(questions_table).where(questions_table.c.status == "PENDING")
            ).mappings().all()]

    def release_questions(self) -> int:
        """Release queued questions from the once-per-run UI hook."""
        return self.clarification.release_questions()

    def get_queued_question_count(self) -> int:
        """Return the number of questions waiting to be surfaced."""
        from sqlalchemy import func

        with Session(self.repository.engine) as session:
            return int(session.execute(
                select(func.count()).select_from(questions_table).where(
                    questions_table.c.status == "QUEUED"
                )
            ).scalar_one())

    def release_next_question_batch(self) -> int:
        """Release one demo batch without applying questions already surfaced today."""
        return self.clarification.release_questions(ignore_daily_cap=True)

    def snooze_question(self, question_id: int) -> bool:
        """Hide one pending inbox question for the configured snooze period."""
        now = self.clock()
        with Session(self.repository.engine) as session:
            result = session.execute(update(questions_table).where(
                questions_table.c.id == question_id,
                questions_table.c.status == "PENDING",
            ).values(
                status="SNOOZED",
                snoozed_until=now + timedelta(hours=INBOX_SNOOZE_HOURS),
            ))
            session.commit()
        return result.rowcount > 0

    def save_budget(self, category: str, monthly_limit: float, month: str) -> None:
        """Create or replace a category budget for a calendar month."""
        if monthly_limit < 0:
            raise ValueError("Budget limit cannot be negative")
        with Session(self.repository.engine) as session:
            existing = session.execute(select(budgets_table).where(
                budgets_table.c.category == category,
                budgets_table.c.month == month,
            ).limit(1)).first()
            if existing:
                session.execute(budgets_table.update().where(
                    budgets_table.c.category == category,
                    budgets_table.c.month == month,
                ).values(monthly_limit=monthly_limit))
            else:
                session.execute(insert(budgets_table).values(
                    category=category,
                    monthly_limit=monthly_limit,
                    month=month,
                ))
            session.commit()

    def get_budget_records(self) -> list[dict[str, object]]:
        """Return persisted budgets with IDs for editing and deletion."""
        with Session(self.repository.engine) as session:
            rows = session.execute(
                select(budgets_table).order_by(
                    budgets_table.c.month, budgets_table.c.category
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    def update_budget(self, budget_id: int, monthly_limit: float) -> None:
        """Update a persisted budget's monthly limit."""
        if monthly_limit < 0:
            raise ValueError("Budget limit cannot be negative")
        with Session(self.repository.engine) as session:
            result = session.execute(budgets_table.update().where(
                budgets_table.c.id == budget_id
            ).values(monthly_limit=monthly_limit))
            if result.rowcount == 0:
                raise ValueError(f"Budget {budget_id} does not exist")
            session.commit()

    def delete_budget(self, budget_id: int) -> bool:
        """Delete a persisted budget by ID."""
        with Session(self.repository.engine) as session:
            result = session.execute(delete(budgets_table).where(
                budgets_table.c.id == budget_id
            ))
            session.commit()
        return result.rowcount > 0

    def reset_demo_data(self) -> None:
        """Clear every application table and remove the persisted ML model."""
        from expense_config.settings import MODEL_PATH

        from expense_ai.storage.database import metadata

        with Session(self.repository.engine) as session:
            for table in reversed(metadata.sorted_tables):
                session.execute(delete(table))
            session.commit()
        self.configure_clarification(
            app_settings.AUTO_ACCEPT_THRESHOLD,
            app_settings.ASK_THRESHOLD,
            app_settings.MAX_QUESTIONS_PER_DAY,
            persist=False,
        )
        self.set_llm_enabled(False, persist=False)
        from expense_ai.ai.categorisers.ml import MLCategoriser

        self.pipeline.categorisers = [
            item for item in self.pipeline.categorisers
            if not isinstance(item, MLCategoriser)
        ]
        model_path = Path(self.model_path or MODEL_PATH)
        if model_path.exists():
            model_path.unlink()

    def get_budgets(self, month: str) -> dict[str, float]:
        """Return recurring defaults overridden by budgets for the requested month."""
        with Session(self.repository.engine) as session:
            rows = session.execute(select(budgets_table).where(
                budgets_table.c.month.in_(("default", month))
            )).mappings().all()
        budgets = {
            row["category"]: float(row["monthly_limit"])
            for row in rows if row["month"] == "default"
        }
        budgets.update({
            row["category"]: float(row["monthly_limit"])
            for row in rows if row["month"] == month
        })
        return budgets

    def get_pending_insights(self) -> list[dict[str, object]]:
        """Return insight cards awaiting Accept or Dismiss."""
        with Session(self.repository.engine) as session:
            rows = session.execute(select(insights_table).where(
                insights_table.c.status == "PENDING"
            )).mappings().all()
        return [dict(row) for row in rows]

    def get_handled_insights(self) -> list[dict[str, object]]:
        """Return accepted and dismissed insights for review or restoration."""
        with Session(self.repository.engine) as session:
            rows = session.execute(select(insights_table).where(
                insights_table.c.status.in_(("ACCEPTED", "DISMISSED"))
            ).order_by(insights_table.c.id.desc())).mappings().all()
        return [dict(row) for row in rows]

    def answer_question(self, question_id: int, answer: str) -> str | None:
        """Apply one answer to all pending questions of that type for the merchant."""
        with Session(self.repository.engine) as session:
            question = session.execute(
                select(questions_table).where(
                    questions_table.c.id == question_id,
                    questions_table.c.status == "PENDING",
                )
            ).mappings().first()
            if question is None:
                return None
            transaction_row = session.execute(
                select(transactions_table).where(
                    transactions_table.c.id == question["transaction_id"]
                )
            ).mappings().first()
            if transaction_row is None:
                return None
            is_category = question["question_type"] == "CATEGORY"
            is_location = question["question_type"] == "LOCATION"
            if is_location:
                merchant_questions = [
                    (question["id"], question["transaction_id"])
                ]
            elif not is_category:
                merchant_questions = session.execute(
                    select(questions_table.c.id, questions_table.c.transaction_id)
                    .join(
                        transactions_table,
                        questions_table.c.transaction_id == transactions_table.c.id,
                    )
                    .where(
                        questions_table.c.question_type == question["question_type"],
                        questions_table.c.status == "PENDING",
                        transactions_table.c.merchant_clean
                        == transaction_row["merchant_clean"],
                    )
                ).all()
        if is_location:
            answer = sanitize_user_text(answer, MAX_LOCATION_LENGTH)
            if not answer:
                raise ValueError("Location cannot be empty")
        elif question["question_type"] == "EXTRA_INFO":
            answer = sanitize_user_text(answer, MAX_NOTE_LENGTH)
        if is_category:
            category = normalize_category_name(
                answer, (item.category for item in self.get_transactions())
            )
            if not category:
                raise ValueError("Category cannot be empty")
            return self._apply_category_answer(
                int(transaction_row["id"]), category
            )
        transaction = self.repository.get(question["transaction_id"])
        if transaction is None:
            return None
        transactions = [
            item for _, transaction_id in merchant_questions
            if (item := self.repository.get(transaction_id)) is not None
        ]
        question_ids = [question_id for question_id, _ in merchant_questions]
        for pending_question_id in question_ids:
            self.clarification.answer_question(pending_question_id, answer)
        count = len(transactions)
        merchant = transaction.merchant_clean if transaction else "Merchant"
        question_type = question["question_type"]
        if question_type == "LOCATION":
            message = f"{merchant} location set to {answer} for {count} transactions."
        elif question_type == "RECURRING":
            message = f"{merchant} recurring status set to {answer} for {count} transactions."
        else:
            message = f"Saved a note for {merchant} on {count} transactions."
        for item in transactions:
            self.log_activity(
                item.id,
                "ANSWER",
                message,
                method=item.method,
                confidence=item.confidence_score,
                explanation=item.explanation,
            )
        self.log_activity(
            transaction.id,
            "ANSWER_ACTION",
            f"Answered {question_type.lower()} question for {merchant}.",
        )
        return message

    def mark_question_unsure(self, question_id: int) -> bool:
        """Lower a pending question's priority and record the user's defer action."""
        with Session(self.repository.engine) as session:
            row = session.execute(
                select(questions_table.c.transaction_id).where(
                    questions_table.c.id == question_id,
                    questions_table.c.status == "PENDING",
                )
            ).first()
            if row is None:
                return False
            result = session.execute(questions_table.update().where(
                questions_table.c.id == question_id,
                questions_table.c.status == "PENDING",
            ).values(priority=QUESTION_NOT_SURE_PRIORITY))
            session.commit()
        if result.rowcount:
            self.log_activity(
                int(row.transaction_id),
                "NOT_SURE",
                "Deferred this question without closing it.",
            )
            return True
        return False

    def correct_category(
        self,
        transaction_id: int,
        category: str,
        apply_to_merchant: bool = True,
    ) -> str:
        """Apply a manual correction through the same learning path as Inbox answers."""
        selected = normalize_category_name(
            category, (item.category for item in self.get_transactions())
        )
        if not selected:
            raise ValueError("Category cannot be empty")
        return self._apply_category_answer(
            transaction_id, selected, apply_to_merchant=apply_to_merchant
        )

    def _apply_category_answer(
        self,
        transaction_id: int,
        category: str,
        apply_to_merchant: bool = True,
    ) -> str:
        """Update merchant transactions and persist reversible learning state."""
        from expense_ai.ai.feedback import FeedbackLearner

        transaction = self.repository.get(transaction_id)
        if transaction is None:
            raise ValueError(f"Transaction {transaction_id} does not exist")
        now = self.clock()
        with Session(self.repository.engine) as session:
            merchant_rows = session.execute(select(transactions_table).where(
                transactions_table.c.merchant_clean == transaction.merchant_clean
            )).mappings().all()
            affected = [
                dict(row) for row in merchant_rows
                if (
                    row["id"] == transaction_id
                    if not apply_to_merchant
                    else row["id"] == transaction_id
                    or not (
                        row["method"] == "USER"
                        and row["status"] in ("CONFIRMED", "CORRECTED")
                        and row["category"] != category
                    )
                )
            ]
            question_filter = (
                questions_table.c.transaction_id == transaction_id
                if not apply_to_merchant
                else transactions_table.c.merchant_clean
                == transaction.merchant_clean
            )
            category_questions = session.execute(
                select(questions_table)
                .join(
                    transactions_table,
                    questions_table.c.transaction_id == transactions_table.c.id,
                )
                .where(
                    question_filter,
                    questions_table.c.question_type == "CATEGORY",
                    questions_table.c.status.in_(("PENDING", "QUEUED")),
                )
            ).mappings().all()
            rule = session.execute(select(merchant_rules_table).where(
                merchant_rules_table.c.pattern == transaction.merchant_clean
            )).mappings().first()
            previous_state: dict[str, object] = {
                "transactions": [
                    {
                        "id": row["id"],
                        "category": row["category"],
                        "status": row["status"],
                        "method": row["method"],
                        "confidence_score": row["confidence_score"],
                        "explanation": row["explanation"],
                    }
                    for row in affected
                ],
                "questions": [
                    {
                        "id": row["id"],
                        "status": row["status"],
                        "answer": row["answer"],
                        "answered_at": row["answered_at"],
                        "surfaced_at": row["surfaced_at"],
                    }
                    for row in category_questions
                ],
                "rule": dict(rule) if rule else None,
            }
            for row in affected:
                status = "CONFIRMED" if row["category"] == category else "CORRECTED"
                session.execute(transactions_table.update().where(
                    transactions_table.c.id == row["id"]
                ).values(
                    category=category,
                    status=status,
                    method="USER",
                    confidence_score=1.0,
                    explanation=f"Confirmed by you on {now.date().isoformat()}",
                ))
            for row in category_questions:
                session.execute(questions_table.update().where(
                    questions_table.c.id == row["id"]
                ).values(status="ANSWERED", answer=category, answered_at=now))
            session.commit()

        learner = FeedbackLearner(self.repository.engine, clock=self.clock)
        learner.record_answer(
            transaction,
            transaction.category,
            category,
            explicit=apply_to_merchant,
        )
        with Session(self.repository.engine) as session:
            previous_state["feedback_id"] = session.execute(
                select(func.max(feedback_table.c.id)).where(
                    feedback_table.c.transaction_id == transaction_id
                )
            ).scalar_one()
        message = (
            f"Confirmed {transaction.merchant_clean} as {category}; "
            f"updated {len(affected)} transactions."
        )
        self.log_activity(
            transaction_id,
            "CATEGORY_ANSWER",
            message,
            method="USER",
            confidence=1.0,
            explanation=f"Confirmed by you on {now.date().isoformat()}",
            previous_state=previous_state,
        )
        if learner.should_retrain():
            self.train_ml_if_ready()
        return message

    def log_activity(
        self,
        transaction_id: int | None,
        event_type: str,
        message: str,
        method: str | None = None,
        confidence: float | None = None,
        explanation: str | None = None,
        previous_state: dict[str, object] | None = None,
    ) -> None:
        """Persist a user-visible AI decision or data change."""
        if transaction_id is None:
            return
        with Session(self.repository.engine) as session:
            session.execute(activity_log_table.insert().values(
                transaction_id=transaction_id,
                event_type=event_type,
                message=message,
                method=method,
                confidence=confidence,
                explanation=explanation,
                previous_state=(
                    json.dumps(previous_state, default=lambda value: value.isoformat())
                    if previous_state is not None else None
                ),
                created_at=self.clock(),
            ))
            session.commit()

    def get_last_category_action(self) -> dict[str, object] | None:
        """Return the most recent category action that can still be undone."""
        with Session(self.repository.engine) as session:
            row = session.execute(
                select(activity_log_table)
                .where(activity_log_table.c.event_type == "CATEGORY_ANSWER")
                .order_by(activity_log_table.c.created_at.desc(),
                          activity_log_table.c.id.desc())
                .limit(1)
            ).mappings().first()
        return dict(row) if row else None

    def undo_category_change(self, transaction_id: int | None = None) -> bool:
        """Restore the latest matching category action and its learning effects."""
        from expense_ai.ai.feedback import FeedbackLearner

        statement = select(activity_log_table).where(
            activity_log_table.c.event_type == "CATEGORY_ANSWER"
        )
        if transaction_id is not None:
            statement = statement.where(
                activity_log_table.c.transaction_id == transaction_id
            )
        statement = statement.order_by(
            activity_log_table.c.created_at.desc(),
            activity_log_table.c.id.desc(),
        ).limit(1)
        with Session(self.repository.engine) as session:
            action = session.execute(statement).mappings().first()
        if action is None or not action["previous_state"]:
            return False
        previous = json.loads(action["previous_state"])
        transaction = self.repository.get(int(action["transaction_id"]))
        if transaction is None:
            return False
        with Session(self.repository.engine) as session:
            for row in previous["transactions"]:
                session.execute(transactions_table.update().where(
                    transactions_table.c.id == row["id"]
                ).values(
                    category=row["category"],
                    status=row["status"],
                    method=row["method"],
                    confidence_score=row["confidence_score"],
                    explanation=row["explanation"],
                ))
            for row in previous["questions"]:
                session.execute(questions_table.update().where(
                    questions_table.c.id == row["id"]
                ).values(
                    status=row["status"],
                    answer=row["answer"],
                    answered_at=(
                        datetime.fromisoformat(row["answered_at"])
                        if row["answered_at"] else None
                    ),
                    surfaced_at=(
                        datetime.fromisoformat(row["surfaced_at"])
                        if row["surfaced_at"] else None
                    ),
                ))
            session.execute(activity_log_table.update().where(
                activity_log_table.c.id == action["id"]
            ).values(event_type="CATEGORY_ANSWER_UNDONE"))
            session.commit()
        FeedbackLearner(
            self.repository.engine, clock=self.clock
        ).undo_correction(
            transaction,
            str(next(
                row["category"] for row in previous["transactions"]
                if row["id"] == transaction.id
            )),
            int(previous["feedback_id"]) if previous.get("feedback_id") else None,
            previous.get("rule"),
        )
        self.log_activity(
            transaction.id,
            "UNDO_CATEGORY_ANSWER",
            f"Undid category confirmation for {transaction.merchant_clean}.",
        )
        return True

    def get_activity_log(
        self, transaction_id: int | None = None, limit: int = 100
    ) -> list[dict[str, object]]:
        """Return recent activity, optionally for one transaction."""
        statement = select(activity_log_table).order_by(
            activity_log_table.c.created_at.desc()
        )
        if transaction_id is not None:
            statement = statement.where(
                activity_log_table.c.transaction_id == transaction_id
            )
        with Session(self.repository.engine) as session:
            rows = session.execute(statement.limit(limit)).mappings().all()
        return [dict(row) for row in rows]

    def get_learning_summary(self) -> dict[str, object]:
        """Return persisted answer/rule totals and the current auto-accept rate."""
        with Session(self.repository.engine) as session:
            learned_rules = session.execute(
                select(func.count()).select_from(merchant_rules_table).where(
                    merchant_rules_table.c.origin == "LEARNED"
                )
            ).scalar_one()
            answer_count = session.execute(
                select(func.count()).select_from(feedback_table)
            ).scalar_one()
        transactions = self.get_transactions()
        auto_count = sum(item.status == "AUTO" for item in transactions)
        return {
            "learned_rules": int(learned_rules),
            "answers": int(answer_count),
            "auto_percent": (
                auto_count / len(transactions) if transactions else 0.0
            ),
            "last_trained_at": self.get_persisted_settings().get(
                "last_trained_at"
            ),
        }

    def get_training_summary(self) -> dict[str, object]:
        """Return the size and category balance from the last successful fit."""
        saved = self.get_persisted_settings()
        try:
            balance = json.loads(saved.get("training_class_balance", "{}"))
        except json.JSONDecodeError:
            balance = {}
        return {
            "last_trained_at": saved.get("last_trained_at"),
            "training_size": int(saved.get("training_set_size", "0")),
            "class_balance": balance,
        }

    def train_ml_if_ready(self) -> TrainingResult:
        """Train the service ML categoriser once enough labelled rows exist."""
        from expense_config.settings import (
            AUTO_ACCEPT_THRESHOLD,
            ML_LEARNED_SAMPLE_WEIGHT,
            ML_RULE_SAMPLE_WEIGHT,
            ML_USER_SAMPLE_WEIGHT,
        )

        from expense_ai.ai.categorisers.ml import MLCategoriser

        if not self.enable_ml_training:
            return TrainingResult(False, "ML training is disabled for this service.")
        ml = next((item for item in self.pipeline.categorisers
                   if item.__class__.__name__ == "MLCategoriser"), None)
        if ml is None:
            ml = MLCategoriser(self.model_path) if self.model_path else MLCategoriser()
        labelled: dict[tuple[str, str], tuple[Transaction, float]] = {}

        def add_training_example(
            transaction: Transaction, category: str, weight: float
        ) -> None:
            if category == "Other":
                return
            merchant = (
                transaction.merchant_clean or transaction.merchant_raw
            ).casefold().strip()
            key = (merchant, category)
            current = labelled.get(key)
            if current is None or weight > current[1]:
                transaction.category = category
                labelled[key] = (transaction, weight)

        with Session(self.repository.engine) as session:
            from expense_ai.storage.database import feedback_table
            feedback = session.execute(select(feedback_table)).mappings().all()
        for row in feedback:
            transaction = self.repository.get(row["transaction_id"])
            if transaction:
                add_training_example(
                    transaction, str(row["chosen_category"]), ML_USER_SAMPLE_WEIGHT
                )
        for item in self.get_transactions():
            if (
                item.method == "USER"
                and item.status in {"CONFIRMED", "CORRECTED"}
            ):
                add_training_example(
                    item, item.category, ML_USER_SAMPLE_WEIGHT
                )
            elif item.method == "LEARNED":
                add_training_example(
                    item, item.category, ML_LEARNED_SAMPLE_WEIGHT
                )
            elif (
                item.method == "RULE"
                and item.confidence_score >= AUTO_ACCEPT_THRESHOLD
            ):
                add_training_example(item, item.category, ML_RULE_SAMPLE_WEIGHT)
        examples = list(labelled.values())
        labelled_transactions = [item for item, _ in examples]
        sample_weights = [weight for _, weight in examples]
        category_counts: dict[str, int] = {}
        for item in labelled_transactions:
            category_counts[item.category] = category_counts.get(item.category, 0) + 1
        retained = [
            (item, weight) for item, weight in zip(
                labelled_transactions, sample_weights, strict=True
            )
            if category_counts[item.category] >= 2
        ]
        labelled_transactions = [item for item, _ in retained]
        sample_weights = [weight for _, weight in retained]
        if (
            len(labelled_transactions) < ML_MIN_LABELLED_EXAMPLES
            or len({item.category for item in labelled_transactions}) < ML_MIN_CATEGORIES
        ):
            categories = len({item.category for item in labelled_transactions})
            return TrainingResult(
                False,
                f"Needs at least {ML_MIN_LABELLED_EXAMPLES} labelled examples in "
                f"at least {ML_MIN_CATEGORIES} categories; you have "
                f"{len(labelled_transactions)} across {categories} categories.",
            )
        ml.train(
            [item.merchant_clean or item.merchant_raw for item in labelled_transactions],
            [item.category for item in labelled_transactions],
            [item.amount for item in labelled_transactions],
            [item.timestamp.hour for item in labelled_transactions],
            sample_weight=sample_weights,
        )
        if not ml.is_trained():
            return TrainingResult(
                False, "Training completed but the model is not available."
            )
        if ml not in self.pipeline.categorisers:
            self.pipeline.categorisers.append(ml)
        class_balance: dict[str, int] = {}
        for item in labelled_transactions:
            class_balance[item.category] = class_balance.get(item.category, 0) + 1
        self._save_settings({
            "last_trained_at": self.clock().isoformat(),
            "training_set_size": str(len(labelled_transactions)),
            "training_class_balance": json.dumps(class_balance, sort_keys=True),
        })
        return TrainingResult(
            True,
            f"Trained on {len(labelled_transactions)} labelled examples across "
            f"{len(class_balance)} categories.",
        )
