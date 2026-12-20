"""Advisor chat view."""

from datetime import datetime

import streamlit as st

from expense_ai.ai.advisor import Advisor
from expense_ai.insights.insight_engine import InsightEngine
from expense_ai.ui.components import (
    SAFE_CALL_FAILED,
    format_date,
    format_gbp,
    page_header,
    safe_call,
)
from expense_config.settings import ADVISOR_SAVINGS_FACT_LIMIT


SUGGESTIONS = (
    "Where can I save?",
    "Why was last month expensive?",
    "Top merchants",
    "Am I over budget?",
    "How much did I spend on food?",
    "What was my biggest purchase?",
)


def render(service: object) -> None:
    """Render a grounded spending conversation with prompt suggestions."""
    page_header(
        "Advisor",
        "Ask a question about your synthetic spending data.",
        ":material/smart_toy:",
    )
    if "advisor_history" not in st.session_state:
        st.session_state.advisor_history = []
    clear_col, _ = st.columns([1, 4])
    if clear_col.button("Clear conversation"):
        st.session_state.advisor_history = []
        st.rerun()
    _render_history()
    question = st.chat_input("Ask about your spending")
    suggestion_columns = st.columns(3)
    suggested_question = None
    for index, suggestion in enumerate(SUGGESTIONS):
        if suggestion_columns[index % len(suggestion_columns)].button(
            suggestion,
            key=f"advisor-suggestion-{index}",
        ):
            suggested_question = suggestion
    submitted = question or suggested_question
    if submitted:
        safe_call("Answering your question", _respond, service, submitted)


def _render_history() -> None:
    """Display previous questions, answers, and their supporting data."""
    for entry in st.session_state.advisor_history:
        role, text = entry[:2]
        chart = entry[2] if len(entry) > 2 else None
        facts = entry[3] if len(entry) > 3 else {}
        context = entry[4] if len(entry) > 4 else ""
        with st.chat_message(role):
            st.write(text)
            if role == "assistant":
                st.caption(context)
                if chart is not None:
                    st.plotly_chart(chart, use_container_width=True)
                with st.expander("How I worked this out"):
                    for label, value in facts.items():
                        st.write(f"**{label}:** {value}")


def _respond(service: object, question: str) -> None:
    """Compute one answer, chart, and transparent fact summary."""
    transactions = safe_call(
        "Loading transactions", service.get_transactions
    )
    if transactions is SAFE_CALL_FAILED:
        _show_failed_response(question)
        return
    now = service.clock()
    month = now.strftime("%Y-%m")
    budgets = safe_call(
        "Loading budgets", service.get_budgets, month
    )
    if budgets is SAFE_CALL_FAILED:
        _show_failed_response(question)
        return
    advisor = Advisor(transactions, now=now, budgets=budgets)
    with st.spinner("Looking at your spending…"):
        answer = advisor.answer(question)
        chart = advisor.chart_for(question)
        facts = _facts_for(question, transactions, budgets, now)
    date_range = _date_range(transactions)
    context = (
        f"Based on {len(transactions)} transactions"
        + (f", {date_range}." if date_range else ".")
    )
    st.session_state.advisor_history.extend([
        ("user", question),
        ("assistant", answer, chart, facts, context),
    ])
    with st.chat_message("user"):
        st.write(question)
    with st.chat_message("assistant"):
        st.write(answer)
        if chart is not None:
            st.plotly_chart(chart, use_container_width=True)
        st.caption(context)
        with st.expander("How I worked this out"):
            for label, value in facts.items():
                st.write(f"**{label}:** {value}")


def _show_failed_response(question: str) -> None:
    """Keep advisor conversation history balanced when required data is unavailable."""
    message = "I could not answer that. Please try again."
    st.session_state.advisor_history.extend([
        ("user", question),
        ("assistant", message, None, {}, ""),
    ])
    with st.chat_message("user"):
        st.write(question)
    with st.chat_message("assistant"):
        st.write(message)


def _facts_for(
    question: str,
    transactions: list[object],
    budgets: dict[str, float],
    now: datetime,
) -> dict[str, object]:
    """Return concrete inputs that ground common advisor intents."""
    facts: dict[str, object] = {
        "Transactions reviewed": len(transactions),
        "Date range": _date_range(transactions) or "No dated transactions",
        "Total spend": format_gbp(sum(item.amount for item in transactions)),
    }
    if not transactions:
        return facts
    lowered = question.casefold()
    if any(term in lowered for term in (
        "save", "reduce", "cut spending",
    )):
        suggestions = InsightEngine(now=now).savings_suggestions(
            transactions
        )[:ADVISOR_SAVINGS_FACT_LIMIT]
        facts["Savings suggestions"] = "; ".join(
            f"{item['category']}: {format_gbp(float(item['monthly_spend']))}/month, "
            f"{item['transaction_count']} transactions, trend {item['trend']}"
            for item in suggestions
        ) or "No controllable spending suggestions were found."
    elif "budget" in lowered:
        monthly = {}
        for item in transactions:
            if item.timestamp.strftime("%Y-%m") == now.strftime("%Y-%m"):
                monthly[item.category] = monthly.get(item.category, 0.0) + item.amount
        facts["Current-month budgets"] = "; ".join(
            f"{category}: {format_gbp(monthly.get(category, 0))} spent of "
            f"{format_gbp(limit)}"
            for category, limit in sorted(budgets.items())
        ) or "No budgets are configured."
    return facts


def _date_range(transactions: list[object]) -> str:
    """Summarise the stored date range without inventing timestamps."""
    if not transactions:
        return ""
    first = min(item.timestamp for item in transactions)
    last = max(item.timestamp for item in transactions)
    return f"{format_date(first)} – {format_date(last)}"
