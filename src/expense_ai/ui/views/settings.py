"""Settings view."""

import os
import random
from datetime import datetime, timedelta

import streamlit as st

from expense_ai.ui.components import SAFE_CALL_FAILED, safe_call
from expense_ai.ui.flash import flash


def render(service: object) -> None:
    """Render settings and reset/simulation controls."""
    st.header("Settings")
    from expense_config import settings

    llm_ready = bool(os.getenv("ANTHROPIC_API_KEY"))
    llm_enabled = st.toggle(
        "Use optional LLM",
        value=bool(service.llm_enabled),
        disabled=not llm_ready,
        help=(
            "Optional AI assistance is available when ANTHROPIC_API_KEY is set."
            if llm_ready else
            "Add ANTHROPIC_API_KEY to your local environment to enable this option."
        ),
    )
    if not llm_ready:
        st.info("Add ANTHROPIC_API_KEY to your local environment to enable the LLM.")
    elif llm_enabled != service.llm_enabled:
        if safe_call(
            "Saving the LLM setting", service.set_llm_enabled, llm_enabled
        ) is not SAFE_CALL_FAILED:
            flash("LLM setting saved.")
    if llm_ready and st.button("Test connection", help="Sends one minimal request."):
        if safe_call(
            "Testing the LLM connection", service.test_llm_connection
        ) is not SAFE_CALL_FAILED:
            flash("Connection successful.")

    auto_threshold = st.slider(
        "Auto-accept threshold",
        0.0,
        1.0,
        float(st.session_state.get(
            "auto_threshold", service.clarification.auto_threshold
        )),
    )
    ask_threshold = st.slider(
        "Question threshold",
        0.0,
        1.0,
        float(st.session_state.get(
            "ask_threshold", service.clarification.ask_threshold
        )),
    )
    question_cap = st.slider(
        "Maximum questions per day",
        1,
        20,
        int(st.session_state.get(
            "question_cap", service.clarification.max_questions_per_day
        )),
    )
    st.session_state.auto_threshold = auto_threshold
    st.session_state.ask_threshold = ask_threshold
    st.session_state.question_cap = question_cap
    if auto_threshold <= ask_threshold:
        st.error("Auto-accept threshold must be greater than question threshold.")
    elif (
        auto_threshold != service.clarification.auto_threshold
        or ask_threshold != service.clarification.ask_threshold
        or question_cap != service.clarification.max_questions_per_day
    ):
        safe_call(
            "Saving clarification settings",
            service.configure_clarification,
            auto_threshold,
            ask_threshold,
            question_cap,
        )
    st.caption("These values apply to transactions ingested after this setting change.")
    if st.button("Reset to defaults"):
        if safe_call(
            "Resetting settings to defaults", service.reset_settings_defaults
        ) is SAFE_CALL_FAILED:
            return
        st.session_state.auto_threshold = settings.AUTO_ACCEPT_THRESHOLD
        st.session_state.ask_threshold = settings.ASK_THRESHOLD
        st.session_state.question_cap = settings.MAX_QUESTIONS_PER_DAY
        flash("Settings reset to defaults.")
        st.rerun()

    if st.button("Simulate new transactions arriving"):
        from expense_ai.models.transaction import Transaction

        seed = int(service.clock().timestamp()) % 100000
        rng = random.Random(seed)
        samples = [
            ("TESCO STORES 4521", "Tesco", "Groceries", 18.0),
            ("PAYPAL *NEW MERCHANT", "paypal new", "Shopping", 47.0),
            ("SQ *NEW CAFE", "Unknown Cafe", "Eating Out", 9.5),
            ("AMZNMKTPLACE", "Amazon", "Shopping", 31.0),
        ]
        before_surfaced = len(safe_call(
            "Loading inbox questions", service.get_pending_questions
        ) or [])
        before_queued = safe_call(
            "Loading queued questions", service.get_queued_question_count
        ) or 0
        history_locations = [
            transaction.location
            for transaction in (
                safe_call("Loading transactions", service.get_transactions) or []
            )
            if transaction.location
        ]
        now = service.clock()
        transactions = []
        with st.spinner("Generating and categorising transactions..."):
            for offset in range(4):
                raw, clean, _, typical = rng.choice(samples)
                transactions.append(Transaction(
                    None,
                    now - timedelta(minutes=offset),
                    round(max(1.0, rng.normalvariate(typical, typical * 0.25)), 2),
                    raw,
                    clean,
                    rng.choice(history_locations) if history_locations else None,
                    category="Other",
                    confidence_score=0.0,
                    status="TENTATIVE",
                    source="SYNTHETIC",
                ))
            ingested = safe_call(
                "Simulating new transactions", service.ingest_all, transactions
            )
            if ingested is SAFE_CALL_FAILED:
                return
        after_surfaced = len(safe_call(
            "Loading inbox questions", service.get_pending_questions
        ) or [])
        after_queued = safe_call(
            "Loading queued questions", service.get_queued_question_count
        ) or 0
        flash(
            f"Added {len(ingested)} fresh transactions; "
            f"{max(0, after_surfaced - before_surfaced)} surfaced and "
            f"{max(0, after_queued - before_queued)} queued questions."
        )
        st.rerun()

    if st.button("Reset demo data"):
        if safe_call(
            "Resetting demo data", service.reset_demo_data
        ) is not SAFE_CALL_FAILED:
            st.cache_resource.clear()
            st.rerun()
