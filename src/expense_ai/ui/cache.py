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
_TRANSACTION_CACHE_KEY = "_expense_ai_transaction_cache"


def transaction_records(
    transactions: list[Transaction],
) -> tuple[tuple[object, ...], ...]:
    """Convert transactions to immutable cache keys and row values."""
    return tuple(
        tuple(getattr(transaction, column) for column in TRANSACTION_COLUMNS)
        for transaction in transactions
    )


def get_cached_transactions(service: object) -> list[Transaction]:
    """Load transactions once per session data version and cache their frame."""
    version = current_data_version()
    cached = st.session_state.get(_TRANSACTION_CACHE_KEY)
    if cached is None or cached["version"] != version:
        transactions = service.get_transactions()
        records = transaction_records(transactions)
        st.session_state[_TRANSACTION_CACHE_KEY] = {
            "version": version,
            "transactions": transactions,
            "frame": pd.DataFrame.from_records(
                records, columns=TRANSACTION_COLUMNS
            ),
        }
    return st.session_state[_TRANSACTION_CACHE_KEY]["transactions"]


def cached_transaction_frame(data_version: int) -> pd.DataFrame:
    """Return a copy of the session-cached frame for the current data version."""
    cached = st.session_state.get(_TRANSACTION_CACHE_KEY)
    if cached is None or cached["version"] != data_version:
        raise RuntimeError("Transactions must be loaded before their cached frame.")
    return cached["frame"].copy()


def current_data_version() -> int:
    """Return the current session cache generation."""
    return int(st.session_state.get("data_version", 0))


def invalidate_data_cache() -> None:
    """Advance the data generation after a write and evict stale cached frames."""
    st.session_state["data_version"] = current_data_version() + 1
    st.cache_data.clear()
