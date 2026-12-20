"""Seeded Streamlit app smoke tests."""

import importlib
from datetime import date, datetime, timedelta
from collections.abc import Iterator

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from expense_config import settings
from expense_ai.ai.pipeline import CategorisationPipeline
from expense_ai.models.transaction import Transaction
from expense_ai.services.app_service import AppService
from expense_ai.sources.synthetic import SyntheticBankSource
from expense_ai.ui.views.inbox import _simulate_transactions as simulate_inbox
from expense_ai.ui.views.settings import _simulate_transactions
from expense_ai.storage.database import create_database
from expense_ai.storage.database import metadata
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from expense_ai.storage.database import questions_table


APP_PATH = "src/expense_ai/ui/app.py"
PAGE_PATH = "src/expense_ai/ui/pages"


@pytest.fixture
def seeded_app_database(
    monkeypatch, tmp_path
) -> Iterator[tuple[AppService, int]]:
    """Point the app at a temporary database seeded with real view data."""
    original_database_url = settings.DATABASE_URL
    database_url = f"sqlite:///{(tmp_path / 'nested' / 'app.db').as_posix()}"
    monkeypatch.setenv("EXPENSE_AI_DATABASE_URL", database_url)
    importlib.reload(settings)
    assert settings.DATABASE_URL == database_url
    monkeypatch.setattr(settings, "MODEL_PATH", tmp_path / "model.joblib")

    engine = create_database(settings.DATABASE_URL)
    service = AppService(engine, CategorisationPipeline([]))
    service.repository.add(Transaction(
        None, datetime(2026, 10, 1, 12), 10.0, "UNKNOWN SHOP", "Unknown Shop",
        "Cambridge", category="Other", status="CONFIRMED",
    ))
    target = service.repository.add(Transaction(
        None, datetime(2026, 11, 1, 12), 12.0, "UNKNOWN SHOP", "Unknown Shop",
        "Wellington", category="Other", status="TENTATIVE",
    ))
    service.repository.add(Transaction(
        None, datetime(2026, 11, 2, 12), 25.0, "CUSTOM MERCHANT",
        "Custom Merchant", "Leeds", category="Custom Category",
        status="CONFIRMED",
    ))
    service.clarification._create_question(
        target, "CATEGORY", "What category is this payment?", ["Groceries", "Other"]
    )
    service.clarification.location_question(target)
    service.clarification.release_questions()
    service.save_budget("Groceries", 100.0, "2026-11")
    st.cache_resource.clear()

    try:
        yield service, target.id
    finally:
        st.cache_resource.clear()
        engine.dispose()
        settings.DATABASE_URL = original_database_url


@pytest.fixture
def empty_app_database(monkeypatch, tmp_path) -> Iterator[AppService]:
    """Point the app at an isolated, empty database."""
    original_database_url = settings.DATABASE_URL
    database_url = f"sqlite:///{(tmp_path / 'empty' / 'app.db').as_posix()}"
    monkeypatch.setenv("EXPENSE_AI_DATABASE_URL", database_url)
    importlib.reload(settings)
    monkeypatch.setattr(settings, "MODEL_PATH", tmp_path / "model.joblib")
    engine = create_database(settings.DATABASE_URL)
    service = AppService(engine, CategorisationPipeline([]))
    st.cache_resource.clear()

    try:
        yield service
    finally:
        st.cache_resource.clear()
        engine.dispose()
        settings.DATABASE_URL = original_database_url


def test_app_loads_without_exceptions(seeded_app_database) -> None:
    """The dashboard renders against seeded temporary data."""
    app = AppTest.from_file(APP_PATH)
    app.run(timeout=30)
    assert not app.exception


def test_dashboard_has_no_warning_elements(seeded_app_database) -> None:
    app = AppTest.from_file(f"{PAGE_PATH}/dashboard.py").run(timeout=30)

    assert not app.warning
    assert not app.exception


def test_app_loads_transactions_once_for_sidebar_and_dashboard(
    seeded_app_database, monkeypatch,
) -> None:
    service, _ = seeded_app_database
    from expense_ai.ui import runtime

    calls = 0
    original = service.get_transactions

    def counted_get_transactions(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(service, "get_transactions", counted_get_transactions)
    monkeypatch.setattr(runtime, "get_service", lambda: service)
    app = AppTest.from_file(APP_PATH).run(timeout=30)

    assert calls == 1
    assert not app.exception


def test_dashboard_quick_range_reapplies_after_manual_range(
    seeded_app_database,
) -> None:
    app = AppTest.from_file(f"{PAGE_PATH}/dashboard.py").run(timeout=30)
    date_range = next(item for item in app.date_input if item.label == "Date range")
    date_range.set_value((date(2026, 10, 1), date(2026, 10, 5))).run(timeout=30)
    next(item for item in app.radio if item.label == "Quick range").set_value(
        "30 days"
    ).run(timeout=30)

    selected = next(item.value for item in app.date_input if item.label == "Date range")
    assert selected != (date(2026, 10, 1), date(2026, 10, 5))
    assert not app.exception


def test_empty_database_shows_welcome_and_every_page_renders(
    empty_app_database,
) -> None:
    """An empty install shows onboarding and keeps every page usable."""
    welcome = AppTest.from_file(APP_PATH).run(timeout=30)
    assert not welcome.exception
    assert any(button.label == "Load demo data" for button in welcome.button)
    assert "reset_confirmation" not in welcome.session_state

    for view in ("Dashboard", "Inbox", "Transactions", "Advisor", "Budgets", "Settings"):
        page = AppTest.from_file(f"{PAGE_PATH}/{view.lower()}.py").run(timeout=30)
        assert not page.exception, view
        assert not page.warning, view


def test_app_hides_navigation_until_transactions_exist(
    empty_app_database, monkeypatch,
) -> None:
    """The empty welcome screen hides page links and restores them after data load."""
    original_navigation = st.navigation
    positions = []

    def observe_navigation(pages, **kwargs):
        positions.append(kwargs.get("position", "sidebar"))
        return original_navigation(pages, **kwargs)

    monkeypatch.setattr(st, "navigation", observe_navigation)
    app = AppTest.from_file(APP_PATH).run(timeout=30)
    assert positions[-1] == "hidden"

    empty_app_database.repository.add(Transaction(
        None, datetime(2026, 11, 1, 12), 10.0, "UNKNOWN", "Unknown",
        "Birmingham",
    ))
    app.session_state["data_version"] = app.session_state["data_version"] + 1
    app.run(timeout=30)

    assert positions[-1] == "sidebar"
    assert not app.exception


def test_each_view_loads_without_exceptions(seeded_app_database) -> None:
    """Every view renders with seeded transactions and questions."""
    for view in ("Dashboard", "Inbox", "Transactions", "Advisor", "Budgets", "Settings"):
        app = AppTest.from_file(f"{PAGE_PATH}/{view.lower()}.py")
        app.run(timeout=30)
        assert not app.exception
        assert not app.warning, view


def test_synthetic_walkthrough_loads_learns_undoes_and_persists(
    empty_app_database, monkeypatch,
) -> None:
    """Exercise the main synthetic-data journey across rendered pages."""
    service = empty_app_database
    monkeypatch.setattr(settings, "DEBUG_TIMINGS", True)
    service.enable_ml_training = False
    service.ingest_all(SyntheticBankSource().fetch_transactions())

    for view in ("Dashboard", "Inbox", "Transactions", "Advisor", "Budgets", "Settings"):
        page = AppTest.from_file(f"{PAGE_PATH}/{view.lower()}.py").run(timeout=60)
        assert not page.exception, view

    inbox = AppTest.from_file(f"{PAGE_PATH}/inbox.py").run(timeout=30)
    pending = service.get_pending_questions()
    category_question = next(
        question for question in pending
        if question["question_type"] == "CATEGORY"
    )
    transaction = service.repository.get(category_question["transaction_id"])
    assert transaction is not None
    merchant = transaction.merchant_clean
    before = {
        item.id: item.category for item in service.get_transactions()
        if item.merchant_clean == merchant
    }
    category = str(category_question["options"]).split("|")[0]
    answer_key = (
        f"q-{category_question['id']}-suggestion-{category}"
    )
    next(button for button in inbox.button if button.key == answer_key).click().run(
        timeout=30
    )
    assert all(
        item.category == category
        for item in service.get_transactions()
        if item.merchant_clean == merchant
    )
    next(button for button in inbox.button if button.label == "Undo answer").click().run(
        timeout=30
    )
    assert {
        item.id: item.category for item in service.get_transactions()
        if item.merchant_clean == merchant
    } == before
    assert not inbox.exception

    advisor = AppTest.from_file(f"{PAGE_PATH}/advisor.py").run(timeout=30)
    next(
        button for button in advisor.button if button.label == "Where can I save?"
    ).click().run(timeout=30)
    assert not advisor.exception
    assert any("Based on" in item.value for item in advisor.caption)

    budgets = AppTest.from_file(f"{PAGE_PATH}/budgets.py").run(timeout=30)
    next(box for box in budgets.selectbox if box.label == "Category").set_value(
        "Groceries"
    ).run(timeout=30)
    next(number for number in budgets.number_input if number.label == "Monthly budget").set_value(
        250.0
    ).run(timeout=30)
    next(button for button in budgets.button if button.label == "Save budget").click().run(
        timeout=30
    )
    assert any(
        record["category"] == "Groceries" and record["monthly_limit"] == 250.0
        for record in service.get_budget_records()
    )

    settings_page = AppTest.from_file(f"{PAGE_PATH}/settings.py").run(timeout=30)
    next(
        slider for slider in settings_page.slider
        if slider.label == "Auto-accept threshold"
    ).set_value(0.95).run(timeout=30)
    next(
        button for button in settings_page.button
        if button.label == "Save AI behaviour"
    ).click().run(timeout=30)
    restarted = AppService(service.repository.engine, CategorisationPipeline([]))
    assert restarted.clarification.auto_threshold == 0.95
    assert not settings_page.exception


def test_inbox_category_answer_updates_data_end_to_end(seeded_app_database) -> None:
    """A user can answer a surfaced Inbox question through the rendered app."""
    service, transaction_id = seeded_app_database
    app = AppTest.from_file(f"{PAGE_PATH}/inbox.py")
    app.run(timeout=30)

    assert "Custom Category" in app.selectbox[0].options
    answer_button = next(button for button in app.button if button.label == "Groceries")
    answer_button.click().run(timeout=30)

    updated = service.repository.get(transaction_id)
    assert updated.category == "Groceries"
    assert updated.method == "USER"
    assert updated.status == "CORRECTED"
    with Session(service.repository.engine) as session:
        assert session.execute(
            select(questions_table.c.status).where(
                questions_table.c.transaction_id == transaction_id,
                questions_table.c.question_type == "CATEGORY",
            )
        ).scalar_one() == "ANSWERED"
    message = "Confirmed Unknown Shop as Groceries; updated 2 transactions."
    assert any(message in item.value for item in app.toast)
    assert sum(message in item.value for item in app.info) == 1
    assert not any(message in item.value for item in app.success)
    assert not app.exception


def test_inbox_location_choices_use_the_merchant_history(
    seeded_app_database,
) -> None:
    """Location buttons show the asked merchant's places, not unrelated cities."""
    app = AppTest.from_file(f"{PAGE_PATH}/inbox.py")
    app.run(timeout=30)

    labels = [button.label for button in app.button]
    assert "Cambridge" in labels
    assert "Leeds" not in labels
    assert not app.exception


def test_transaction_search_treats_regex_characters_literally(
    seeded_app_database,
) -> None:
    """Searching for regex metacharacters does not crash the Transactions view."""
    app = AppTest.from_file(f"{PAGE_PATH}/transactions.py")
    app.run(timeout=30)
    app.text_input[0].set_value("*(").run(timeout=30)

    assert not app.exception


def test_transaction_confidence_is_rendered_as_a_percentage(
    seeded_app_database,
) -> None:
    service, _ = seeded_app_database
    service.repository.add(Transaction(
        None, datetime(2026, 11, 3), 18.0, "CONFIDENCE TEST", "Confidence Test",
        "Bristol", category="Shopping", status="CONFIRMED",
        confidence_score=0.85,
    ))
    app = AppTest.from_file(f"{PAGE_PATH}/transactions.py").run(timeout=30)

    frame = next(
        item.value for item in app.dataframe
        if "Confidence" in item.value.columns
    )
    displayed = frame.loc[
        frame["Merchant"] == "Confidence Test", "Confidence"
    ].iloc[0]
    assert displayed == 85
    assert not app.exception


def test_correction_table_respects_transaction_page_limit(
    seeded_app_database,
) -> None:
    service, _ = seeded_app_database
    for index in range(settings.TRANSACTION_PAGE_SIZE + 1):
        service.repository.add(Transaction(
            None, datetime(2026, 11, 4) + timedelta(seconds=index),
            float(index + 1), f"PAGE {index}", f"Page {index}",
            "Bristol", category="Shopping", status="CONFIRMED",
        ))
    app = AppTest.from_file(f"{PAGE_PATH}/transactions.py").run(timeout=30)

    correction_frames = [
        item.value for item in app.dataframe
        if {"Date", "Merchant", "Amount", "Category", "Status"}
        .issubset(item.value.columns)
    ]
    assert correction_frames
    assert max(len(frame) for frame in correction_frames) <= settings.TRANSACTION_PAGE_SIZE
    next(
        button for button in app.button if button.key == "correction-page-next"
    ).click().run(timeout=30)
    correction_table = next(
        item.value for item in app.dataframe
        if "Method" not in item.value.columns
        and {"Date", "Merchant", "Amount", "Category", "Status"}
        .issubset(item.value.columns)
    )
    assert "Page 0" in correction_table["Merchant"].tolist()
    assert not app.exception


def test_null_transaction_status_is_rendered_safely() -> None:
    from expense_ai.ui.views.transactions import _status_label

    assert _status_label(None) == "Unknown"


def test_advisor_failure_keeps_user_and_assistant_history_balanced(
    seeded_app_database, monkeypatch,
) -> None:
    from expense_ai.ui import runtime

    service, _ = seeded_app_database
    monkeypatch.setattr(runtime, "get_service", lambda: service)
    monkeypatch.setattr(
        service, "get_transactions",
        lambda: (_ for _ in ()).throw(RuntimeError("database unavailable")),
    )
    app = AppTest.from_file(f"{PAGE_PATH}/advisor.py").run(timeout=30)
    next(
        button for button in app.button if button.label == "Where can I save?"
    ).click().run(timeout=30)

    history = app.session_state["advisor_history"]
    assert [entry[0] for entry in history] == ["user", "assistant"]
    assert history[1][1] == "I could not answer that. Please try again."
    assert not app.exception


def test_settings_reset_clears_seeded_app_and_reruns(
    seeded_app_database,
) -> None:
    """The Settings reset button clears all app data and returns to the empty state."""
    service, _ = seeded_app_database
    app = AppTest.from_file(f"{PAGE_PATH}/settings.py")
    app.run(timeout=30)
    app.session_state["_reset_dialog_id"] = 0
    app.session_state["confirm-reset-text-1"] = "RESET"
    next(button for button in app.button if button.label == "Reset demo data").click().run(
        timeout=30
    )
    assert service.get_transactions()
    confirm_button = next(
        button for button in app.button if button.label == "Confirm reset"
    )
    assert not confirm_button.disabled
    confirm_button.click().run(timeout=30)

    assert not app.exception
    assert any("Demo data reset." in item.value for item in app.info)
    assert service.get_transactions() == []
    with Session(service.repository.engine) as session:
        counts = {
            table.name: session.execute(
                select(func.count()).select_from(table)
            ).scalar_one()
            for table in metadata.sorted_tables
        }
    assert all(count == 0 for count in counts.values()), counts


def test_advisor_savings_suggestion_uses_transaction_facts(
    seeded_app_database,
) -> None:
    """The Advisor suggestion chip returns a grounded savings recommendation."""
    service, _ = seeded_app_database
    for day, amount in ((1, 45.0), (12, 30.0), (24, 25.0)):
        service.repository.add(Transaction(
            None, datetime(2026, 11, day), amount,
            "PAYPAL *JDSPORTS", "JD Sports", "Birmingham",
            category="Shopping", status="CONFIRMED",
        ))

    app = AppTest.from_file(f"{PAGE_PATH}/advisor.py")
    app.run(timeout=30)
    next(
        button for button in app.button if button.label == "Where can I save?"
    ).click().run(timeout=30)

    assert not app.exception
    assert any("Shopping" in item.value for item in app.markdown)
    assert any("Based on" in item.value for item in app.caption)


def test_settings_save_persists_thresholds_after_service_restart(
    seeded_app_database,
) -> None:
    """Changing AI thresholds in Settings survives a new service instance."""
    service, _ = seeded_app_database
    app = AppTest.from_file(f"{PAGE_PATH}/settings.py")
    app.run(timeout=30)
    next(
        slider for slider in app.slider
        if slider.label == "Auto-accept threshold"
    ).set_value(0.9).run(timeout=30)
    next(
        button for button in app.button if button.label == "Save AI behaviour"
    ).click().run(timeout=30)

    restarted = AppService(service.repository.engine, CategorisationPipeline([]))
    assert restarted.clarification.auto_threshold == 0.9
    assert not app.exception


def test_budget_form_saves_a_month_specific_limit(seeded_app_database) -> None:
    """A budget created from the Budgets view is stored for the selected month."""
    service, _ = seeded_app_database
    app = AppTest.from_file(f"{PAGE_PATH}/budgets.py")
    app.run(timeout=30)
    next(
        box for box in app.selectbox if box.label == "Category"
    ).set_value("Groceries").run(timeout=30)
    next(
        number for number in app.number_input if number.label == "Monthly budget"
    ).set_value(125.0).run(timeout=30)
    next(
        button for button in app.button if button.label == "Save budget"
    ).click().run(timeout=30)

    record = next(
        row for row in service.get_budget_records()
        if row["category"] == "Groceries"
    )
    assert record["month"] == "2026-11"
    assert record["monthly_limit"] == 125.0
    assert not app.exception


def test_budget_delete_cancel_closes_the_dialog(seeded_app_database) -> None:
    app = AppTest.from_file(f"{PAGE_PATH}/budgets.py").run(timeout=30)
    next(button for button in app.button if button.label == "Delete").click().run(
        timeout=30
    )
    assert any(button.label == "Cancel" for button in app.button)
    next(button for button in app.button if button.label == "Cancel").click().run(
        timeout=30
    )

    assert not any(button.label == "Cancel" for button in app.button)
    assert not app.exception


def test_settings_reset_dialog_uses_no_persistent_reopen_flag(
    seeded_app_database,
) -> None:
    app = AppTest.from_file(f"{PAGE_PATH}/settings.py").run(timeout=30)
    next(button for button in app.button if button.label == "Reset demo data").click().run(
        timeout=30
    )

    assert "reset_confirmation" not in app.session_state
    assert any(field.label == "Type RESET" for field in app.text_input)
    assert not app.exception


def test_settings_reset_cancel_closes_dialog(seeded_app_database) -> None:
    app = AppTest.from_file(f"{PAGE_PATH}/settings.py").run(timeout=30)
    next(button for button in app.button if button.label == "Reset demo data").click().run(
        timeout=30
    )
    next(button for button in app.button if button.label == "Cancel").click().run(
        timeout=30
    )
    assert not any(field.label == "Type RESET" for field in app.text_input)
    next(
        slider for slider in app.slider if slider.label == "Auto-accept threshold"
    ).set_value(0.9).run(timeout=30)
    assert not any(field.label == "Type RESET" for field in app.text_input)
    assert not app.exception


def test_budget_slider_stays_in_sync_with_number_input(
    seeded_app_database,
) -> None:
    """Quick budget selection updates the editable amount control."""
    app = AppTest.from_file(f"{PAGE_PATH}/budgets.py")
    app.run(timeout=30)
    next(
        slider for slider in app.slider if slider.label == "Quick budget selection"
    ).set_value(200.0).run(timeout=30)

    assert next(
        number for number in app.number_input if number.label == "Monthly budget"
    ).value == 200.0
    assert not app.exception


def test_settings_simulation_uses_synthetic_source_and_selected_count(
    seeded_app_database,
) -> None:
    """The Data tab adds the selected number of bundled synthetic transactions."""
    service, _ = seeded_app_database
    before = len(service.get_transactions())
    app = AppTest.from_file(f"{PAGE_PATH}/settings.py")
    app.run(timeout=30)
    next(
        button for button in app.button if button.label == "Simulate new transactions"
    ).click().run(timeout=30)

    added = service.get_transactions()[before:]
    assert len(added) == 4
    assert all(item.source == "SYNTHETIC" for item in added)
    assert not app.exception


def test_scenario_simulation_is_distinct_and_never_duplicates(
    seeded_app_database,
) -> None:
    """New-merchant and holiday simulation change data and avoid duplicate rows."""
    service, _ = seeded_app_database
    fixed_now = datetime(2026, 6, 30, 12)
    service.clock = lambda: fixed_now
    service.clarification.clock = service.clock
    existing = service.get_transactions()
    existing_merchants = {item.merchant_clean for item in existing}

    new_rows = _simulate_transactions(service, 4, "New merchants")
    assert new_rows
    assert all(item.merchant_clean not in existing_merchants for item in new_rows)
    assert any(
        item.merchant_raw.startswith(("PAYPAL *", "SQ *"))
        or any(char.isdigit() for char in item.merchant_raw)
        for item in new_rows
    )

    trip_rows = _simulate_transactions(service, 4, "Holiday trip")
    assert trip_rows
    assert all(item.location in {"Manchester", "London", "Liverpool"} for item in trip_rows)

    before = len(service.get_transactions())
    normal_rows = _simulate_transactions(service, 4, "Normal week")
    after_first = len(service.get_transactions())
    repeated_rows = _simulate_transactions(service, 4, "Normal week")
    after_second = len(service.get_transactions())
    assert len(normal_rows) == 4
    assert len(repeated_rows) == 4
    assert after_first - before == 4
    assert after_second - after_first == 4
    transactions = service.get_transactions()
    signatures = [
        (item.timestamp, item.amount, item.merchant_raw)
        for item in transactions
    ]
    assert len(signatures) == len(set(signatures))


def test_inbox_simulation_uses_recent_unique_transaction_rows(
    seeded_app_database,
) -> None:
    """Inbox simulation creates fresh timestamps and does not repeat rows."""
    service, _ = seeded_app_database
    fixed_now = datetime(2026, 6, 30, 12)
    service.clock = lambda: fixed_now
    service.clarification.clock = service.clock

    first = simulate_inbox(service)
    second = simulate_inbox(service)
    added = first + second

    assert len(added) == 10
    earliest = fixed_now - timedelta(days=settings.SIMULATION_RECENT_DAYS)
    assert all(earliest <= item.timestamp <= fixed_now for item in added)
    signatures = [
        (item.timestamp, item.amount, item.merchant_raw)
        for item in service.get_transactions()
    ]
    assert len(signatures) == len(set(signatures))


def test_not_sure_button_records_a_defer_action_and_keeps_question_open(
    seeded_app_database,
) -> None:
    """Inbox Not sure lowers priority without closing the question."""
    service, transaction_id = seeded_app_database
    question = service.get_pending_questions()[0]
    app = AppTest.from_file(f"{PAGE_PATH}/inbox.py").run(timeout=30)
    next(button for button in app.button if button.label == "Not sure").click().run(
        timeout=30
    )

    current = next(
        row for row in service.get_pending_questions()
        if row["transaction_id"] == transaction_id
    )
    assert current["status"] == "PENDING"
    assert current["priority"] < 0
    assert service.get_activity_log(transaction_id)[0]["event_type"] == "NOT_SURE"
    assert question["id"] == current["id"]
    assert not app.exception


def test_reset_clears_session_slider_values(
    seeded_app_database,
) -> None:
    """Resetting demo data restores all three persisted slider defaults."""
    service, _ = seeded_app_database
    app = AppTest.from_file(f"{PAGE_PATH}/settings.py").run(timeout=30)
    next(slider for slider in app.slider if slider.label == "Auto-accept threshold").set_value(
        0.95
    ).run(timeout=30)
    next(slider for slider in app.slider if slider.label == "Question threshold").set_value(
        0.4
    ).run(timeout=30)
    next(slider for slider in app.slider if slider.label == "Maximum questions per day").set_value(
        8
    ).run(timeout=30)
    next(button for button in app.button if button.label == "Save AI behaviour").click().run(
        timeout=30
    )
    app.session_state["_reset_dialog_id"] = 0
    app.session_state["confirm-reset-text-1"] = "RESET"
    next(button for button in app.button if button.label == "Reset demo data").click().run(
        timeout=30
    )
    next(button for button in app.button if button.label == "Confirm reset").click().run(
        timeout=30
    )

    assert next(slider.value for slider in app.slider
                if slider.label == "Auto-accept threshold") == settings.AUTO_ACCEPT_THRESHOLD
    assert next(slider.value for slider in app.slider
                if slider.label == "Question threshold") == settings.ASK_THRESHOLD
    assert next(slider.value for slider in app.slider
                if slider.label == "Maximum questions per day") == settings.MAX_QUESTIONS_PER_DAY
    assert not app.exception


def test_llm_settings_feedback_is_immediate_and_provider_errors_are_friendly(
    seeded_app_database, monkeypatch,
) -> None:
    """Settings shows LLM feedback in the action run without exposing errors."""
    from expense_ai.ai.categorisers.llm import LLMConnectionError
    from expense_ai.ui import runtime

    service, _ = seeded_app_database
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-token")
    monkeypatch.setattr(runtime, "get_service", lambda: service)
    monkeypatch.setattr(
        service, "test_llm_connection",
        lambda: (_ for _ in ()).throw(LLMConnectionError("provider internals")),
    )
    app = AppTest.from_file(f"{PAGE_PATH}/settings.py").run(timeout=30)
    next(toggle for toggle in app.toggle if toggle.label == "Use optional LLM").set_value(
        True
    ).run(timeout=30)

    assert any("LLM setting saved." in item.value for item in app.success)
    next(button for button in app.button if button.label == "Test connection").click().run(
        timeout=30
    )

    assert any(
        "Could not reach the provider; check your key and network" in item.value
        for item in app.error
    )
    assert all(
        "provider internals" not in item.value for item in app.code
    )
    assert not app.exception


def test_model_settings_explain_why_training_is_not_ready(
    seeded_app_database,
) -> None:
    """Settings reports the current sample count instead of a generic failure."""
    app = AppTest.from_file(f"{PAGE_PATH}/settings.py").run(timeout=30)
    next(button for button in app.button if button.label == "Retrain model").click().run(
        timeout=30
    )

    assert any(
        "at least 10 labelled examples in at least 2 categories" in item.value
        and "you have" in item.value
        for item in app.info
    )
    assert not app.exception


def test_budget_insight_can_be_handled_and_undone_in_fragment(
    seeded_app_database,
) -> None:
    """Insight accept/undo updates only its fragment and preserves handled rows."""
    service, _ = seeded_app_database
    service.repository.add(Transaction(
        None, datetime(2026, 11, 12), 40.0,
        "PAYPAL *JDSPORTS", "JD Sports", "Birmingham",
        category="Shopping", status="CONFIRMED",
    ))
    app = AppTest.from_file(f"{PAGE_PATH}/budgets.py").run(timeout=30)
    next(button for button in app.button if button.label == "Accept").click().run(
        timeout=30
    )

    handled = service.get_handled_insights()
    assert handled
    assert not app.exception
    assert any("Insight saved to Handled." in item.value for item in app.toast)
    next(button for button in app.button if button.label == "Undo").click().run(
        timeout=30
    )
    assert not service.get_handled_insights()
    assert service.get_pending_insights()
    assert not app.exception
    assert any("Insight returned to your list." in item.value for item in app.info)
    all_insights = service.get_pending_insights() + service.get_handled_insights()
    titles = [item["title"] for item in all_insights]
    assert len(titles) == len(set(titles))


def test_budget_insights_include_over_and_nearly_at_limit_statuses(
    seeded_app_database, monkeypatch,
) -> None:
    """Budget-generated insight cards include over-limit and warning statuses."""
    service, _ = seeded_app_database
    service.clock = lambda: datetime(2026, 11, 25, 12)
    service.save_budget("Takeaways", 100.0, "2026-11")
    service.repository.add(Transaction(
        None, datetime(2026, 11, 12), 120.0,
        "DELIVEROO", "Deliveroo", "Birmingham",
        category="Takeaways", status="CONFIRMED",
    ))
    service.repository.add(Transaction(
        None, datetime(2026, 11, 15), 85.0,
        "TESCO", "Tesco", "Birmingham",
        category="Groceries", status="CONFIRMED",
    ))
    monkeypatch.setattr("expense_ai.ui.runtime.get_service", lambda: service)

    app = AppTest.from_file(f"{PAGE_PATH}/budgets.py").run(timeout=30)
    titles = {item["title"] for item in service.get_pending_insights()}

    assert any("Over budget" in title and "Takeaways" in title for title in titles)
    assert any("Nearly at limit" in title and "Groceries" in title for title in titles)
    assert not app.exception
