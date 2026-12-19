"""Small, explicitly invalidated UI data caches."""

import streamlit as st
import pandas as pd

from expense_ai.models.transaction import Transaction


TRANSACTION_COLUMNS = (
    "id",
    "timestamp",
    "amount",
    "merchant_raw",
    "merchant_clean",
    "location",
    "category",
    "confidence_score",
    "status",
    "explanation",
    "source",
    "true_category",
    "method",
    "is_recurring",
    "note",
    "mcc",
)


def transaction_records(
    transactions: list[Transaction],
) -> tuple[tuple[object, ...], ...]:
    """Convert transactions to immutable cache keys and row values."""
    return tuple(
        tuple(getattr(transaction, column) for column in TRANSACTION_COLUMNS)
        for transaction in transactions
    )


@st.cache_data(show_spinner=False)
def cached_transaction_frame(
    records: tuple[tuple[object, ...], ...],
    data_version: int,
) -> pd.DataFrame:
    """Build a reusable transaction DataFrame keyed by the session data version."""
    del data_version
    return pd.DataFrame.from_records(records, columns=TRANSACTION_COLUMNS)


def current_data_version() -> int:
    """Return the current session cache generation."""
    return int(st.session_state.get("data_version", 0))


def invalidate_data_cache() -> None:
    """Advance the data generation after a write and evict stale cached frames."""
    st.session_state["data_version"] = current_data_version() + 1
    st.cache_data.clear()
