"""Transactions Streamlit view."""

import pandas as pd
import streamlit as st

from expense_ai.ui.components import SAFE_CALL_FAILED, safe_call
from expense_ai.ui.flash import flash

def render(service: object) -> None:
    """Show searchable transaction records."""
    st.header("Transactions")
    transactions = safe_call("Loading transactions", service.get_transactions) or []
    if not transactions:
        st.info("No transactions yet.")
        return
    frame = pd.DataFrame([vars(transaction) for transaction in transactions])
    search = st.text_input("Search merchant")
    if search:
        frame = frame[
            frame["merchant_raw"].str.contains(
                search, case=False, na=False, regex=False
            )
        ]
    st.dataframe(frame, use_container_width=True)
    st.subheader("Activity log")
    activity = safe_call(
        "Loading the activity log", service.get_activity_log, limit=30
    ) or []
    if activity:
        activity_frame = pd.DataFrame(activity)
        columns = [
            "created_at", "event_type", "transaction_id", "message", "method",
            "confidence",
        ]
        st.dataframe(
            activity_frame.reindex(columns=columns),
            use_container_width=True,
        )
    else:
        st.info("No AI decisions or answers have been recorded yet.")

    st.subheader("Correct categorisation")
    selected = st.selectbox("Transaction", [f"{item.id}: {item.merchant_clean} (£{item.amount:.2f})"
                                             for item in transactions],
                            format_func=lambda value: value)
    if selected:
        transaction_id = int(selected.split(":", 1)[0])
        transaction = next(
            (item for item in transactions if item.id == transaction_id), None
        )
        if transaction is None:
            st.warning("That transaction is no longer available.")
            return
        category = st.text_input("Correct category", transaction.category,
                                 key=f"category-{transaction_id}")
        col1, col2 = st.columns(2)
        if col1.button("Correct", key=f"correct-{transaction_id}"):
            message = safe_call(
                "Correcting the category",
                service.correct_category,
                transaction_id,
                category,
            )
            if message is not SAFE_CALL_FAILED:
                flash(message)
                st.rerun()
        if col2.button("Undo", key=f"undo-{transaction_id}"):
            if safe_call(
                "Undoing the category change",
                service.undo_category_change,
                transaction_id,
            ):
                flash("Correction undone.", "info")
                st.rerun()
            else:
                flash(
                    "No correction is available to undo for this transaction.",
                    "info",
                )
                st.rerun()
        with st.expander("Why this category?"):
            st.write(f"Method: {transaction.method or 'RULE'}")
            st.write(f"Confidence: {transaction.confidence_score:.0%}")
            st.write(transaction.explanation or "No explanation was recorded.")
        with st.expander(f"History for transaction {transaction_id}"):
            history = safe_call(
                "Loading transaction history",
                service.get_activity_log,
                transaction_id=transaction_id,
            ) or []
            if history:
                st.dataframe(pd.DataFrame(history), use_container_width=True)
            else:
                st.info("No history is recorded for this transaction.")
