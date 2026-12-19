"""Advisor chat view."""

import streamlit as st
from expense_ai.ai.advisor import Advisor
from expense_ai.ui.components import safe_call


def render(service: object) -> None:
    """Render a grounded offline advisor chat with session history."""
    st.header("Advisor")
    if "advisor_history" not in st.session_state:
        st.session_state.advisor_history = []
    for entry in st.session_state.advisor_history:
        role, text = entry[:2]
        chart = entry[2] if len(entry) > 2 else None
        with st.chat_message(role):
            st.write(text)
            if chart is not None:
                st.plotly_chart(chart, use_container_width=True)
    question = st.chat_input("Ask about your spending")
    if question:
        month = service.clock().strftime("%Y-%m")
        transactions = safe_call(
            "Loading transactions", service.get_transactions
        ) or []
        budgets = safe_call(
            "Loading budgets", service.get_budgets, month
        ) or {}
        advisor = Advisor(
            transactions,
            now=service.clock(),
            budgets=budgets,
        )
        answer = advisor.answer(question)
        chart = advisor.chart_for(question)
        st.session_state.advisor_history.append(("user", question, None))
        st.session_state.advisor_history.append(("assistant", answer, chart))
        with st.chat_message("user"):
            st.write(question)
        with st.chat_message("assistant"):
            st.write(answer)
            if chart is not None:
                st.plotly_chart(chart, use_container_width=True)
