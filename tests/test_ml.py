"""Tests for the optional ML categoriser."""

from datetime import datetime

from sqlalchemy import insert
from sqlalchemy.orm import Session

from expense_ai.ai.categorisers.ml import MLCategoriser
from expense_ai.ai.categorisers.rule import RuleCategoriser
from expense_ai.ai.feedback import FeedbackLearner
from expense_ai.ai.pipeline import CategorisationPipeline
from expense_ai.models.transaction import Transaction
from expense_ai.services.app_service import AppService
from expense_ai.storage.database import feedback_table
from expense_ai.storage.repository import TransactionRepository


def test_training_readiness_reports_the_reason_when_data_is_insufficient(engine):
    service = AppService(engine, CategorisationPipeline([RuleCategoriser()]))

    result = service.train_ml_if_ready()

    assert result.trained is False
    assert "at least 10 labelled examples in at least 2 categories" in result.reason
    assert "you have 0" in result.reason


def test_reset_removes_the_in_memory_trained_model(engine, monkeypatch, tmp_path):
    from expense_ai.models.transaction import Prediction

    model = MLCategoriser(tmp_path / "model.joblib")
    model.model = object()
    monkeypatch.setattr(
        MLCategoriser,
        "categorise",
        lambda self, transaction: Prediction("Shopping", 0.99, "stale", "ML"),
    )
    service = AppService(
        engine,
        CategorisationPipeline([RuleCategoriser(), model]),
        model_path=tmp_path / "model.joblib",
    )

    service.reset_demo_data()

    assert not any(isinstance(item, MLCategoriser) for item in service.pipeline.categorisers)
    saved = service.ingest(Transaction(
        None, datetime(2026, 11, 25), 20.0, "UNKNOWN SHOP", "Unknown Shop",
        "Birmingham",
    ))
    assert saved.method == "RULE"


def test_ml_low_confidence_before_training(tmp_path) -> None:
    """An untrained model fails safely with low confidence."""
    categoriser = MLCategoriser(tmp_path / "missing.joblib")
    prediction = categoriser.categorise(
        Transaction(None, datetime.now(), 10.0, "Tesco", "Tesco", "Birmingham")
    )
    assert prediction.confidence_score < 0.50


def test_ml_training_uses_feedback_not_true_category(engine, tmp_path, monkeypatch) -> None:
    """Feedback labels train ML; synthetic true_category is ignored."""
    service = AppService(engine, CategorisationPipeline([RuleCategoriser()]))
    learner = FeedbackLearner(engine, promotion_count=100)
    transactions = []
    for index in range(10):
        category = "Groceries" if index < 5 else "Transport"
        transaction = Transaction(
            None, datetime(2026, 11, 24, 12), 10.0,
            f"MERCHANT {index}", f"Merchant {index}", "Birmingham",
            category=category, status="TENTATIVE",
            true_category="Never-Use-This",
        )
        saved = service.ingest(transaction)
        learner.record_answer(saved, category, category)
        saved.status = "CONFIRMED"
        service.repository.update(saved)
        transactions.append(transaction)
    captured = {}

    def capture_train(
        self, merchants, categories, amounts, hours, sample_weight=None
    ):
        captured["categories"] = list(categories)
        captured["merchants"] = list(merchants)
        captured["weights"] = list(sample_weight or [])
        self.model = ("trained", object())
        self.model_path = tmp_path / "feedback.joblib"

    monkeypatch.setattr(MLCategoriser, "train", capture_train)
    result = service.train_ml_if_ready()
    assert result.trained
    assert set(captured["categories"]) == {"Groceries", "Transport"}
    assert "Never-Use-This" not in captured["categories"]
    assert set(captured["weights"]) == {4.0}


def test_single_example_category_does_not_block_training(engine, tmp_path, monkeypatch) -> None:
    """A custom category with one example is excluded from otherwise valid training."""
    service = AppService(engine, CategorisationPipeline([RuleCategoriser()]))
    repository = TransactionRepository(engine)
    categories = ["Groceries"] * 5 + ["Transport"] * 5 + ["Custom"]
    for index, category in enumerate(categories):
        transaction = repository.add(Transaction(
            None, datetime(2026, 11, 24, 12), 10.0,
            f"MERCHANT {index}", f"Merchant {index}", "Birmingham",
            category=category, method="USER",
        ))
        with Session(engine) as session:
            session.execute(insert(feedback_table).values(
                transaction_id=transaction.id,
                predicted_category="Other",
                chosen_category=category,
                merchant_clean=transaction.merchant_clean,
                created_at=datetime.now(),
            ))
            session.commit()
    captured = {}

    def capture_train(
        self, merchants, selected_categories, amounts, hours, sample_weight=None
    ):
        captured["categories"] = list(selected_categories)
        captured["weights"] = list(sample_weight or [])
        self.model = ("trained", object())

    monkeypatch.setattr(MLCategoriser, "train", capture_train)
    result = service.train_ml_if_ready()
    assert result.trained
    assert len(captured["categories"]) == 10
    assert "Custom" not in captured["categories"]
    assert set(captured["weights"]) == {4.0}


def test_retrained_model_uses_user_corrected_merchant_category(engine, tmp_path) -> None:
    """Corrected merchant examples affect predictions for similar merchant names."""
    service = AppService(
        engine, CategorisationPipeline([RuleCategoriser()]), model_path=tmp_path / "model.joblib"
    )
    repository = TransactionRepository(engine)
    for index in range(5):
        repository.add(Transaction(
            None, datetime(2026, 11, 24, 12), 12.0,
            f"Coffee House {index}", f"Coffee House {index}", "Birmingham",
            category="Eating Out", status="CORRECTED", method="USER",
        ))
        repository.add(Transaction(
            None, datetime(2026, 11, 24, 12), 20.0,
            f"Market Store {index}", f"Market Store {index}", "Birmingham",
            category="Groceries", status="CONFIRMED", method="USER",
        ))

    result = service.train_ml_if_ready()
    assert result.trained
    model = next(
        item for item in service.pipeline.categorisers
        if isinstance(item, MLCategoriser)
    )
    prediction = model.categorise(Transaction(
        None, datetime(2026, 11, 24, 12), 11.0,
        "Coffee House nearby", "Coffee House nearby", "Birmingham",
    ))
    assert prediction.category == "Eating Out"


def test_corrupt_ml_model_file_falls_back_to_untrained(tmp_path) -> None:
    """A corrupt model file is logged and does not prevent categoriser startup."""
    model_path = tmp_path / "corrupt.joblib"
    model_path.write_bytes(b"not a joblib model")

    categoriser = MLCategoriser(model_path)

    assert not categoriser.is_trained()
