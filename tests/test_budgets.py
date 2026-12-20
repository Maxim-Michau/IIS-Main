"""Tests for recurring and month-specific budgets."""

from datetime import datetime

import pandas as pd

from expense_ai.ai.categorisers.rule import RuleCategoriser
from expense_ai.ai.pipeline import CategorisationPipeline
from expense_ai.insights.insight_engine import InsightEngine
from expense_ai.models.transaction import Transaction
from expense_ai.services.app_service import AppService
from expense_ai.ui.month_selector import current_month_is_partial
from expense_ai.ui.views.dashboard import (
    _format_signed_gbp,
    _month_spend_comparison,
)


def test_default_budget_applies_each_month_and_specific_month_overrides(engine) -> None:
    service = AppService(engine, CategorisationPipeline([RuleCategoriser()]))
    service.save_budget("Takeaways", 150.0, "default")
    service.save_budget("Takeaways", 200.0, "2026-02")

    assert service.get_budgets("2026-01") == {"Takeaways": 150.0}
    assert service.get_budgets("2026-02") == {"Takeaways": 200.0}
    assert service.get_budgets("2026-03") == {"Takeaways": 150.0}


def test_recurring_takeaways_budget_warns_in_every_over_budget_month(engine) -> None:
    service = AppService(engine, CategorisationPipeline([RuleCategoriser()]))
    service.save_budget("Takeaways", 150.0, "default")
    transactions = [
        Transaction(
            None, datetime(year, month, 20), 1480.0, "DELIVEROO", "Deliveroo",
            "Birmingham", "Takeaways",
        )
        for year, month in ((2026, 1), (2026, 2), (2026, 3))
    ]

    for month in (1, 2, 3):
        warnings = InsightEngine(service.get_budgets(f"2026-{month:02d}")).budget_warnings(
            transactions, 2026, month
        )
        assert warnings
        assert "over the £150.00 budget" in warnings[0]
        assert "£1480.00 spent" in warnings[0]


def test_saved_budget_can_be_edited_and_deleted(engine) -> None:
    """Budget records expose stable IDs for editing and deletion."""
    service = AppService(engine, CategorisationPipeline([RuleCategoriser()]))
    service.save_budget("Groceries", 100.0, "2026-03")
    record = service.get_budget_records()[0]

    service.update_budget(int(record["id"]), 0.0)
    assert service.get_budgets("2026-03") == {"Groceries": 0.0}
    assert service.delete_budget(int(record["id"]))
    assert service.get_budget_records() == []


def test_current_month_partial_label_uses_injected_time() -> None:
    """Current-month status is deterministic at month boundaries."""
    assert current_month_is_partial(datetime(2026, 11, 29))
    assert not current_month_is_partial(datetime(2026, 11, 30, 23, 59))


def test_month_spend_compares_same_days_for_tenth_and_twenty_eighth() -> None:
    frame = pd.DataFrame({
        "timestamp": pd.to_datetime([
            "2026-03-01", "2026-03-10", "2026-02-01", "2026-02-10",
            "2026-02-20", "2026-02-28",
        ]),
        "amount": [10.0, 10.0, 5.0, 5.0, 100.0, 100.0],
    })

    march_current, march_previous, march_delta = _month_spend_comparison(
        frame, datetime(2026, 3, 10, 12)
    )
    february_current, january_previous, february_delta = _month_spend_comparison(
        pd.DataFrame({
            "timestamp": pd.to_datetime([
                "2026-02-01", "2026-02-28", "2026-01-01", "2026-01-28",
                "2026-01-29", "2026-01-31",
            ]),
            "amount": [10.0, 10.0, 5.0, 5.0, 100.0, 100.0],
        }),
        datetime(2026, 2, 28, 12),
    )

    assert (march_current, march_previous, march_delta) == (20.0, 10.0, 10.0)
    assert (february_current, january_previous, february_delta) == (20.0, 10.0, 10.0)
    assert _format_signed_gbp(-12.0) == "-£12.00"
    assert _format_signed_gbp(12.0) == "+£12.00"
