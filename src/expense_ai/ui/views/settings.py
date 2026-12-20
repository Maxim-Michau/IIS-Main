"""Settings view."""

import logging
import os
from datetime import timedelta

import pandas as pd
import streamlit as st
from expense_config import settings as app_settings
from expense_config.settings import (
    SIMULATION_HOLIDAY_LOCATIONS,
    SIMULATION_RECENT_DAYS,
    SIMULATION_SEED_MODULUS,
)

from expense_ai.sources.synthetic import select_recent_unique_transactions
from expense_ai.ui.cache import invalidate_data_cache
from expense_ai.ui.components import SAFE_CALL_FAILED, safe_call
from expense_ai.ui.flash import flash


def render(service: object) -> None:
    """Render AI, synthetic data, model, and product information settings."""
    st.title(":material/settings: Settings")
    ai_tab, data_tab, model_tab, about_tab = st.tabs(
        ["AI behaviour", "Data", "Model", "About"]
    )
    with ai_tab:
        _render_ai_settings(service)
    with data_tab:
        _render_data_settings(service)
    with model_tab:
        _render_model_settings(service)
    with about_tab:
        _render_about()


def _render_ai_settings(service: object) -> None:
    """Configure confidence thresholds and optional provider access."""
    st.subheader("When should I ask?")
    auto_key, ask_key, cap_key = (
        "setting_auto_threshold",
        "setting_ask_threshold",
        "setting_question_cap",
    )
    st.session_state.setdefault(auto_key, service.clarification.auto_threshold)
    st.session_state.setdefault(ask_key, service.clarification.ask_threshold)
    st.session_state.setdefault(cap_key, service.clarification.max_questions_per_day)
    auto = st.slider(
        "Auto-accept threshold",
        0.0,
        1.0,
        step=0.05,
        format="%.2f",
        key=auto_key,
        help="Higher confidence means a prediction can be accepted without asking.",
    )
    ask = st.slider(
        "Question threshold",
        0.0,
        1.0,
        step=0.05,
        format="%.2f",
        key=ask_key,
        help="Below this confidence, a transaction remains tentative.",
    )
    cap = st.slider(
        "Maximum questions per day",
        1,
        20,
        key=cap_key,
        help="Limits interruptions; extra questions stay queued.",
    )
    transactions = safe_call(
        "Loading confidence distribution", service.get_transactions
    ) or []
    _render_threshold_band(transactions, auto, ask)
    valid = 0 <= ask < auto <= 1 and cap >= 1
    changed = (
        auto != service.clarification.auto_threshold
        or ask != service.clarification.ask_threshold
        or cap != service.clarification.max_questions_per_day
    )
    if not valid:
        st.error("Set the question threshold below the auto-accept threshold.")
    if st.button("Save AI behaviour", type="primary", disabled=not (valid and changed)):
        with st.spinner("Saving AI behaviour…"):
            result = safe_call(
                "Saving AI behaviour",
                service.configure_clarification,
                auto,
                ask,
                cap,
            )
        if result is not SAFE_CALL_FAILED:
            invalidate_data_cache()
            flash("AI behaviour settings saved.")
            st.rerun()
    if st.button("Reset to defaults", disabled=not changed):
        with st.spinner("Resetting settings…"):
            result = safe_call(
                "Resetting settings", service.reset_settings_defaults
            )
        if result is SAFE_CALL_FAILED:
            return
        st.session_state[auto_key] = app_settings.AUTO_ACCEPT_THRESHOLD
        st.session_state[ask_key] = app_settings.ASK_THRESHOLD
        st.session_state[cap_key] = app_settings.MAX_QUESTIONS_PER_DAY
        invalidate_data_cache()
        flash("AI behaviour reset to defaults.")
        st.rerun()
    st.caption(
        "These settings apply to transactions ingested after you save them."
    )

    st.divider()
    st.subheader("Optional language model")
    llm_ready = bool(os.getenv("ANTHROPIC_API_KEY"))
    llm_enabled = st.toggle(
        "Use optional LLM",
        value=bool(service.llm_enabled),
        disabled=not llm_ready,
        help=(
            "The local advisor works without this option."
            if llm_ready else
            "Set ANTHROPIC_API_KEY in your local environment to enable this option."
        ),
    )
    if not llm_ready:
        st.info("The offline advisor remains available without an API key.")
    elif llm_enabled != service.llm_enabled:
        with st.spinner("Updating the optional LLM setting…"):
            result = safe_call(
                "Saving the LLM setting", service.set_llm_enabled, llm_enabled
            )
        if result is not SAFE_CALL_FAILED:
            invalidate_data_cache()
            st.success("LLM setting saved.")
    if llm_ready and st.button(
        "Test connection",
        help="Sends one minimal request and never displays or logs the API key.",
    ):
        with st.spinner("Testing the connection…"):
            result = safe_call(
                "Testing the LLM connection", _test_llm_connection, service
            )
        if result is True:
            st.success("Connection successful.")


def _test_llm_connection(service: object) -> bool:
    """Translate provider connectivity errors without exposing provider details."""
    from expense_ai.ai.categorisers.llm import LLMConnectionError

    try:
        service.test_llm_connection()
    except LLMConnectionError as error:
        logging.getLogger(__name__).error(
            "LLM connection check failed (%s).", type(error).__name__
        )
        st.error("Could not reach the provider; check your key and network.")
        return False
    return True


def _render_threshold_band(
    transactions: list[object], auto_threshold: float, ask_threshold: float
) -> None:
    """Show the live expected distribution across all three decisions."""
    confidences = [float(item.confidence_score or 0) for item in transactions]
    total = max(1, len(confidences))
    automatic = sum(value >= auto_threshold for value in confidences) / total
    questions = sum(
        ask_threshold <= value < auto_threshold for value in confidences
    ) / total
    tentative = max(0.0, 1 - automatic - questions)
    st.caption(
        f"About {automatic:.0%} auto-accepted · {questions:.0%} may ask · "
        f"{tentative:.0%} tentative"
    )
    bands = (
        ("Auto-accepted", automatic, "#15803D"),
        ("May ask", questions, "#B45309"),
        ("Tentative", tentative, "#475569"),
    )
    st.markdown(
        '<div style="display:flex;height:24px;border-radius:8px;overflow:hidden">'
        + "".join(
            f'<div title="{label}: {fraction:.0%}" '
            f'style="width:{fraction:.3%};background:{color};'
            f'color:white;text-align:center;font-size:.75rem">'
            f'{label if fraction >= .15 else ""}</div>'
            for label, fraction, color in bands
        )
        + "</div>",
        unsafe_allow_html=True,
    )


def _render_data_settings(service: object) -> None:
    """Simulate, regenerate, reset, and export synthetic transaction data."""
    st.subheader("Synthetic data")
    count = st.slider(
        "Transactions to simulate",
        min_value=app_settings.SIMULATION_MIN_COUNT,
        max_value=app_settings.SIMULATION_MAX_COUNT,
        value=app_settings.SIMULATION_DEFAULT_COUNT,
        help="Add a small batch generated from the bundled synthetic bank source.",
    )
    scenario = st.selectbox(
        "Scenario",
        app_settings.SIMULATION_SCENARIOS,
        help="Choose the kind of synthetic activity to add.",
    )
    if st.button("Simulate new transactions", type="primary"):
        with st.spinner("Generating synthetic transactions…"):
            ingested = safe_call(
                "Simulating transactions", _simulate_transactions,
                service, count, scenario,
            )
        if ingested is not SAFE_CALL_FAILED and ingested:
            invalidate_data_cache()
            flash(f"Added {len(ingested)} synthetic transactions.")
            st.rerun()
    if st.button("Review questions in Inbox"):
        st.switch_page("pages/inbox.py")

    transactions = safe_call(
        "Loading transactions for export", service.get_transactions
    ) or []
    if transactions:
        export = pd.DataFrame([{
            "date": item.timestamp,
            "merchant": item.merchant_clean,
            "amount": item.amount,
            "category": item.category,
            "method": item.method,
            "confidence": item.confidence_score,
            "status": item.status,
            "location": item.location,
        } for item in transactions])
        st.download_button(
            "Export all transactions as CSV",
            data=export.to_csv(index=False),
            file_name="expense-ai-synthetic-transactions.csv",
            mime="text/csv",
        )
    else:
        st.button(
            "Export all transactions as CSV",
            disabled=True,
            help="There are no transactions to export yet.",
        )

    st.divider()
    st.subheader("Reset demo data")
    st.caption("Reset removes saved transactions, budgets, feedback, and the model.")
    if st.button("Reset demo data", type="secondary"):
        _reset_confirmation(service, regenerate=False)
    if st.button("Regenerate demo data"):
        _reset_confirmation(service, regenerate=True)


def _simulate_transactions(
    service: object,
    count: int,
    scenario: str,
) -> list[object]:
    """Select a reproducible scenario from the configured synthetic source."""
    from expense_ai.sources.synthetic import SyntheticBankSource

    now = service.clock()
    seed = int(now.timestamp()) % SIMULATION_SEED_MODULUS
    source_scenario = {
        "Normal week": "normal_week",
        "New merchants": "new_merchants",
        "Holiday trip": "holiday_trip",
    }.get(scenario)
    if source_scenario is None:
        raise ValueError(f"Unknown simulation scenario: {scenario}")
    generated = list(
        SyntheticBankSource(
            seed=seed,
            months=1,
            end_date=now,
            scenario=source_scenario,
        ).fetch_transactions()
    )
    existing = service.get_transactions()
    if scenario == "Normal week":
        earliest = now - timedelta(days=SIMULATION_RECENT_DAYS)
        candidates = [item for item in generated if item.timestamp >= earliest]
    elif scenario == "New merchants":
        candidates = [
            item for item in generated if item.merchant_clean not in existing
        ]
    else:
        candidates = [
            item for item in generated
            if item.location in SIMULATION_HOLIDAY_LOCATIONS
        ]
    if not candidates:
        st.warning(f"Could not generate transactions for the {scenario} scenario.")
        return []
    transactions = select_recent_unique_transactions(
        candidates, existing, count, now, seed
    )
    if len(transactions) < count:
        st.warning(
            f"Only {len(transactions)} unique transactions were available for "
            f"the {scenario} scenario; no rows were added."
        )
        return []
    return service.ingest_all(transactions)


def _reset_confirmation(service: object, regenerate: bool) -> None:
    """Require explicit confirmation without retaining an open-dialog flag."""
    title = "Regenerate synthetic demo data" if regenerate else "Reset demo data"
    dialog_id = int(st.session_state.get("_reset_dialog_id", 0)) + 1
    st.session_state["_reset_dialog_id"] = dialog_id
    input_key = f"confirm-reset-text-{dialog_id}"

    @st.dialog(title)
    def dialog() -> None:
        st.write(
            "This permanently removes the current local demo data. "
            "Type RESET to confirm."
        )
        typed = st.text_input("Type RESET", key=input_key)
        cancel, confirm = st.columns(2)
        cancel.button(
            "Cancel", on_click=_close_reset_confirmation, args=(input_key,)
        )
        confirm.button(
            "Confirm reset",
            type="primary",
            disabled=typed != "RESET",
            on_click=_confirm_reset,
            args=(service, regenerate, input_key),
        )
    dialog()


def _close_reset_confirmation(input_key: str) -> None:
    """Discard typed reset confirmation when Cancel is clicked."""
    st.session_state.pop(input_key, None)


def _confirm_reset(
    service: object, regenerate: bool, input_key: str
) -> None:
    """Reset local data and refresh UI state after an explicit confirmation."""
    with st.spinner("Resetting local data…"):
        result = safe_call("Resetting demo data", service.reset_demo_data)
        if result is SAFE_CALL_FAILED:
            return
        if regenerate:
            st.cache_resource.clear()
            from expense_ai.ui.runtime import get_service

            fresh_service = safe_call(
                "Restarting the application service", get_service
            )
            if fresh_service is SAFE_CALL_FAILED:
                return
            demo = safe_call(
                "Regenerating synthetic data",
                _load_demo_data,
                fresh_service,
            )
            if demo is SAFE_CALL_FAILED:
                return
    st.session_state.pop(input_key, None)
    for key in (
        "setting_auto_threshold",
        "setting_ask_threshold",
        "setting_question_cap",
    ):
        st.session_state.pop(key, None)
    invalidate_data_cache()
    st.cache_resource.clear()
    flash(
        "Synthetic demo data regenerated."
        if regenerate else
        "Demo data reset.",
        "success" if regenerate else "info",
    )


def _load_demo_data(service: object) -> list[object]:
    """Load synthetic transactions using the same source as first-run setup."""
    from expense_ai.sources.synthetic import SyntheticBankSource

    rows = list(SyntheticBankSource(end_date=service.clock()).fetch_transactions())
    return service.ingest_all(rows)


def _render_model_settings(service: object) -> None:
    """Show the last trained model's exact sample and class counts."""
    summary = safe_call("Loading model summary", service.get_training_summary)
    if summary is SAFE_CALL_FAILED:
        return
    st.subheader("Training data")
    st.metric("Training-set size", summary["training_size"])
    trained_at = summary["last_trained_at"]
    st.metric("Last trained", str(trained_at or "Not trained yet"))
    balance = summary["class_balance"]
    if balance:
        st.dataframe(
            pd.DataFrame([
                {"Category": category, "Training examples": count}
                for category, count in sorted(balance.items())
            ]),
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.info("The model will train once enough labelled examples are available.")
    if st.button("Retrain model"):
        with st.spinner("Training the model…"):
            result = safe_call("Training the model", service.train_ml_if_ready)
        if result is not SAFE_CALL_FAILED:
            if result.trained:
                invalidate_data_cache()
                st.success(result.reason)
            else:
                st.info(result.reason)


def _render_about() -> None:
    """Explain local storage, dependencies, and the synthetic-data boundary."""
    st.subheader("About Expense AI")
    st.write("A student expense tracker built with Python, SQLAlchemy, and Streamlit.")
    st.write(
        "All bundled transactions are synthetic demonstrations. The app does not "
        "connect to a real bank."
    )
    st.write(
        "Transactions and preferences are stored locally in the configured SQLite "
        "database. The optional language model is off by default."
    )
    st.caption("Version 0.1.0 · Synthetic demo data only")
