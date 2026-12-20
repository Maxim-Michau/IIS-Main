"""Expense-ai Streamlit entry point."""

from pathlib import Path

import streamlit as st

from expense_ai.ui.components import SAFE_CALL_FAILED, safe_call
from expense_ai.ui.cache import get_cached_transactions
from expense_ai.ui.flash import flash
from expense_ai.ui.runtime import get_service
from expense_ai.ui.theme import inject_css


st.set_page_config(
    page_title="expense-ai",
    page_icon="💷",
    layout="wide",
    initial_sidebar_state="expanded",
)
inject_css()
st.session_state.setdefault("data_version", 0)

service = safe_call("Starting the application", get_service)
if service is SAFE_CALL_FAILED:
    st.stop()

page_directory = Path(__file__).resolve().parent / "pages"
pages = [
    st.Page(page_directory / "dashboard.py", title="Dashboard", icon=":material/dashboard:", default=True),
    st.Page(page_directory / "inbox.py", title="Inbox", icon=":material/inbox:"),
    st.Page(page_directory / "transactions.py", title="Transactions", icon=":material/receipt_long:"),
    st.Page(page_directory / "advisor.py", title="Advisor", icon=":material/smart_toy:"),
    st.Page(page_directory / "budgets.py", title="Budgets", icon=":material/savings:"),
    st.Page(page_directory / "settings.py", title="Settings", icon=":material/settings:"),
]
safe_call("Releasing queued questions", service.release_questions)
pending = safe_call("Loading inbox questions", service.get_pending_questions)
if pending is SAFE_CALL_FAILED:
    pending = []
transactions = safe_call(
    "Loading transactions", get_cached_transactions, service
)
if transactions is SAFE_CALL_FAILED:
    transactions = []
navigation = st.navigation(
    pages, position="sidebar" if transactions else "hidden"
)

st.sidebar.title("expense-ai")
st.sidebar.caption("Student spending, made clearer")
st.sidebar.markdown(f"**Inbox · {len(pending)} need an answer**")
if transactions:
    first = min(item.timestamp for item in transactions)
    last = max(item.timestamp for item in transactions)
    st.sidebar.caption(
        f"Data: {first.day} {first:%b} – {last.day} {last:%b %Y}"
    )
else:
    st.sidebar.caption("Data: no transactions yet")
st.sidebar.divider()
st.sidebar.caption("Expense AI · 0.1.0")
st.sidebar.caption("Demo data (synthetic)")

if not transactions:
    with st.container(border=True):
        st.title("A clearer picture of student spending")
        st.write(
            "Expense AI learns how you spend, asks when it is unsure, and helps "
            "you find practical ways to save."
        )
        st.markdown(
            "- Categorise transactions and explain each decision\n"
            "- Learn from your answers, with a way to undo changes\n"
            "- See budgets, trends, and grounded savings suggestions"
        )
        if st.button("Load demo data", type="primary"):
            from expense_ai.sources.synthetic import SyntheticBankSource

            with st.status("Preparing synthetic demo data", expanded=True) as status:
                status.update(label="Generating synthetic transactions")
                demo_transactions = SyntheticBankSource().fetch_transactions()
                previous_training_state = service.enable_ml_training
                service.enable_ml_training = False
                ingested = safe_call(
                    "Loading demo data", service.ingest_all, demo_transactions
                )
                service.enable_ml_training = previous_training_state
                if ingested is SAFE_CALL_FAILED:
                    status.update(label="Demo data could not be loaded", state="error")
                    st.stop()
                status.update(label="Training the model")
                safe_call("Training the model", service.train_ml_if_ready)
                status.update(label="Queueing inbox questions")
                status.update(label="Demo data is ready", state="complete")
            from expense_ai.ui.cache import invalidate_data_cache

            invalidate_data_cache()
            flash(f"Loaded {len(ingested)} synthetic transactions.")
            st.rerun()
else:
    navigation.run()
