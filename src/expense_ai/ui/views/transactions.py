"""Transactions Streamlit view."""

from datetime import datetime

import pandas as pd
import streamlit as st

from expense_ai.models.categories import DEFAULT_CATEGORIES
from expense_ai.ui.cache import (
    cached_transaction_frame,
    current_data_version,
    get_cached_transactions,
    invalidate_data_cache,
)
from expense_ai.ui.components import (
    SAFE_CALL_FAILED,
    confidence_meter,
    format_date,
    format_gbp,
    method_chip,
    page_header,
    safe_call,
)
from expense_ai.ui.flash import flash
from expense_config.settings import (
    CORRECTION_HISTORY_LIMIT,
    MAX_CATEGORY_LENGTH,
    TRANSACTION_ACTIVITY_LIMIT,
    TRANSACTION_PAGE_SIZE,
)


STATUS_LABELS = {
    "AUTO": "Auto",
    "CONFIRMED": "Confirmed",
    "CORRECTED": "Corrected",
    "TENTATIVE": "Tentative",
    "PENDING": "Pending",
}
METHOD_LABELS = {
    "LEARNED": "Learned",
    "RULE": "Rule",
    "FUZZY": "Similar merchant",
    "ML": "Machine learning",
    "CONTEXT": "Context",
    "LLM": "AI assistant",
    "USER": "Your answer",
}


def render(service: object) -> None:
    """Render a curated, filterable transaction table and activity history."""
    page_header(
        "Transactions",
        "Search, review, and correct the decisions made about your spending.",
        ":material/receipt_long:",
    )
    transactions = safe_call(
        "Loading transactions", get_cached_transactions, service
    ) or []
    if not transactions:
        st.info("No transactions yet.")
        return
    frame = cached_transaction_frame(current_data_version()).rename(columns={
        "timestamp": "Date",
        "merchant_clean": "Merchant",
        "amount": "Amount",
        "category": "Category",
        "confidence_score": "Confidence",
        "status": "Status",
        "location": "Location",
    })
    frame["Method"] = frame["method"].map(
        lambda value: METHOD_LABELS.get(str(value or "").upper(), "Other")
    )
    frame["Status"] = frame["Status"].map(_status_label)
    frame["Location"] = frame["Location"].fillna("Unknown")
    filtered = _filter_transactions(frame)
    if filtered is None:
        return
    st.caption(
        f"Showing {len(filtered):,} of {len(frame):,} transactions · "
        f"total {format_gbp(float(filtered['Amount'].sum()))}"
    )
    all_tab, correction_tab, activity_tab = st.tabs(
        ["All transactions", "Correct a category", "Activity log"]
    )
    with all_tab:
        _render_all_transactions(filtered)
    with correction_tab:
        _render_correction(service, transactions, filtered)
    with activity_tab:
        _render_activity(service)


def _filter_transactions(frame: pd.DataFrame) -> pd.DataFrame | None:
    """Apply text, category, status, date, and amount filters."""
    search_col, category_col, status_col = st.columns([1.3, 1, 1])
    search = search_col.text_input(
        "Search merchant",
        placeholder="Search by merchant name",
        help="Search is literal; punctuation is treated as text.",
    )
    categories = category_col.multiselect(
        "Categories",
        sorted(frame["Category"].dropna().unique()),
        placeholder="All categories",
        key="transactions-categories",
    )
    statuses = status_col.multiselect(
        "Status",
        sorted(frame["Status"].dropna().unique()),
        placeholder="All statuses",
        key="transactions-statuses",
    )
    date_values = pd.to_datetime(frame["Date"]).dt.date
    min_date, max_date = date_values.min(), date_values.max()
    date_range = st.date_input(
        "Date range",
        value=(min_date, max_date),
        min_value=min_date,
        max_value=max_date,
        key="transactions-date-range",
    )
    min_amount = float(frame["Amount"].min())
    max_amount = float(frame["Amount"].max())
    amount_range = st.slider(
        "Amount range",
        min_value=min_amount,
        max_value=max_amount if max_amount > min_amount else min_amount + 0.01,
        value=(min_amount, max_amount if max_amount > min_amount else min_amount + 0.01),
        step=0.01,
        format="£%.2f",
        help="Show transactions whose amounts fall within this range.",
        key="transactions-amount-range",
    )
    filtered = frame.copy()
    if search:
        filtered = filtered[
            filtered["Merchant"].str.contains(search, case=False, na=False, regex=False)
        ]
    if categories:
        filtered = filtered[filtered["Category"].isin(categories)]
    if statuses:
        filtered = filtered[filtered["Status"].isin(statuses)]
    if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
        filtered = filtered[
            (pd.to_datetime(filtered["Date"]).dt.date >= date_range[0])
            & (pd.to_datetime(filtered["Date"]).dt.date <= date_range[1])
        ]
    filtered = filtered[
        filtered["Amount"].between(amount_range[0], amount_range[1])
    ]
    return filtered


def _render_all_transactions(filtered: pd.DataFrame) -> None:
    """Display sortable records, technical fields, and a filtered CSV export."""
    show_technical = st.toggle(
        "Show technical columns",
        help="Expose the internal transaction ID and simulated bank MCC.",
        key="transactions-technical",
    )
    columns = [
        "Date", "Merchant", "Amount", "Category", "Method",
        "Confidence", "Status", "Location",
    ]
    if show_technical:
        columns += ["id", "mcc"]
    max_page = max(
        1, (len(filtered) + TRANSACTION_PAGE_SIZE - 1) // TRANSACTION_PAGE_SIZE
    )
    visible = _paginated_transactions(filtered, "transactions-page", max_page)
    visible = visible.copy()
    visible["Confidence"] = (
        visible["Confidence"].fillna(0).mul(100).round().astype(int)
    )
    st.dataframe(
        visible[columns],
        hide_index=True,
        use_container_width=True,
        column_config={
            "Date": st.column_config.DatetimeColumn("Date", format="ddd D MMM, HH:mm"),
            "Amount": st.column_config.NumberColumn("Amount", format="£%.2f"),
            "Confidence": st.column_config.ProgressColumn(
                "Confidence", min_value=0, max_value=100, format="%d%%",
            ),
            "id": st.column_config.NumberColumn("ID", format="%d"),
        },
        key="transactions-table",
    )
    st.download_button(
        "Download filtered CSV",
        data=filtered[columns].to_csv(index=False),
        file_name="expense-ai-transactions.csv",
        mime="text/csv",
        help=f"Export the {len(filtered)} filtered transactions.",
    )


def _render_correction(
    service: object,
    transactions: list[object],
    frame: pd.DataFrame,
) -> None:
    """Select a row, explain its current category, and apply a correction."""
    choices = frame.sort_values("Date", ascending=False)
    max_page = max(
        1, (len(choices) + TRANSACTION_PAGE_SIZE - 1) // TRANSACTION_PAGE_SIZE
    )
    visible = _paginated_transactions(choices, "correction-page", max_page)
    if visible.empty:
        st.info("No transactions match the current filters.")
        return
    labels = {
        int(row["id"]): (
            f"{row['Merchant']} · {format_date(row['Date'])} · "
            f"{format_gbp(float(row['Amount']))}"
        )
        for _, row in visible.iterrows()
    }
    selection = st.dataframe(
        visible[["Date", "Merchant", "Amount", "Category", "Status"]],
        hide_index=True,
        use_container_width=True,
        on_select="rerun",
        selection_mode="single-row",
        key="transaction-correction-table",
    )
    selected_rows = selection.selection.rows
    selected_id = (
        int(visible.iloc[selected_rows[0]]["id"])
        if selected_rows else
        st.selectbox(
            "Or choose a transaction",
            list(labels),
            format_func=labels.__getitem__,
            key="correction-transaction",
        )
    )
    transaction = next(
        (item for item in transactions if item.id == selected_id), None
    )
    if transaction is None:
        st.warning("That transaction is no longer available.")
        return
    with st.container(border=True):
        st.subheader(transaction.merchant_raw)
        st.write(
            f"{format_date(transaction.timestamp)} · "
            f"{format_gbp(transaction.amount)} · {transaction.location or 'Unknown'}"
        )
        method_chip(transaction.method or "Other")
        confidence_meter(float(transaction.confidence_score or 0))
        st.write(transaction.explanation or "No explanation was recorded.")
    categories = list(dict.fromkeys(
        list(DEFAULT_CATEGORIES)
        + [item.category for item in transactions if item.category]
    ))
    current_category = transaction.category if transaction.category in categories else categories[0]
    selected_category = st.selectbox(
        "Correct category",
        categories,
        index=categories.index(current_category),
        key=f"correct-category-{selected_id}",
    )
    custom_category = st.text_input(
        "Or create a category",
        max_chars=MAX_CATEGORY_LENGTH,
        placeholder="Enter a new category",
        key=f"custom-correct-category-{selected_id}",
    )
    apply_to_merchant = st.checkbox(
        f"Apply to all {transaction.merchant_clean} transactions",
        value=True,
        key=f"apply-merchant-{selected_id}",
        help="When selected, matching transactions and the learned merchant rule are updated.",
    )
    correct_column, undo_column = st.columns(2)
    if correct_column.button("Correct category", type="primary"):
        with st.spinner("Updating the category…"):
            result = safe_call(
                "Correcting the category",
                service.correct_category,
                int(selected_id),
                custom_category.strip() or selected_category,
                apply_to_merchant,
            )
        if result is not SAFE_CALL_FAILED:
            invalidate_data_cache()
            flash(str(result))
            st.rerun()
    history = safe_call(
        "Checking correction history",
        service.get_activity_log,
        transaction_id=int(selected_id),
        limit=CORRECTION_HISTORY_LIMIT,
    ) or []
    can_undo = any(
        item.get("event_type") == "CATEGORY_ANSWER" and item.get("previous_state")
        for item in history
    )
    if undo_column.button(
        "Undo correction",
        disabled=not can_undo,
        help=(
            "Restore the previous category."
            if can_undo else
            "There is no category correction to undo for this transaction."
        ),
    ):
        with st.spinner("Restoring the previous category…"):
            undone = safe_call(
                "Undoing the category change",
                service.undo_category_change,
                int(selected_id),
            )
        if undone:
            invalidate_data_cache()
            flash("Correction undone.", "info")
            st.rerun()
        else:
            flash("No correction was available to undo.", "info")
            st.rerun()
    with st.expander("History for this transaction"):
        history = safe_call(
            "Loading transaction history",
            service.get_activity_log,
            transaction_id=int(selected_id),
            limit=CORRECTION_HISTORY_LIMIT,
        ) or []
        if history:
            _activity_table(history, service.clock())
        else:
            st.info("No history is recorded for this transaction.")


def _paginated_transactions(
    frame: pd.DataFrame, state_key: str, max_page: int
) -> pd.DataFrame:
    """Render pagination controls and return the selected transaction page."""
    page = min(
        max(0, int(st.session_state.get(state_key, 0))), max_page - 1
    )
    st.session_state[state_key] = page
    if max_page > 1:
        previous, label, following = st.columns([1, 2, 1])
        if previous.button(
            "Previous", key=f"{state_key}-previous", disabled=page == 0
        ):
            st.session_state[state_key] = page - 1
            st.rerun()
        label.caption(f"Page {page + 1} of {max_page}")
        if following.button(
            "Next", key=f"{state_key}-next", disabled=page >= max_page - 1
        ):
            st.session_state[state_key] = page + 1
            st.rerun()
    start = page * TRANSACTION_PAGE_SIZE
    return frame.iloc[start:start + TRANSACTION_PAGE_SIZE]


def _status_label(value: object) -> str:
    """Map known statuses and safely title-case unexpected or missing values."""
    label = str(value or "Unknown")
    return STATUS_LABELS.get(label.upper(), label.title())


def _render_activity(service: object) -> None:
    """Show readable, filterable recent activity, including missing fields."""
    activity = safe_call(
        "Loading the activity log",
        service.get_activity_log,
        limit=TRANSACTION_ACTIVITY_LIMIT,
    ) or []
    if not activity:
        st.info("No AI decisions or answers have been recorded yet.")
        return
    event_types = sorted({
        str(row.get("event_type") or "Other") for row in activity
    })
    selected_types = st.multiselect(
        "Event type",
        event_types,
        default=event_types,
        help="Filter the recent activity by event type.",
    )
    selected = [
        row for row in activity
        if (row.get("event_type") or "Other") in selected_types
    ]
    _activity_table(selected, service.clock())


def _activity_table(
    activity: list[dict[str, object]], now: datetime
) -> None:
    """Render log rows with safe fallbacks for nullable columns."""
    rows = []
    for item in activity:
        created_at = item.get("created_at")
        age = (
            max(0, int((now - created_at).total_seconds() // 60))
            if isinstance(created_at, datetime) else None
        )
        relative = (
            "just now" if age is not None and age < 1
            else f"{age} min ago" if age is not None and age < 60
            else f"{age // 60} hr ago" if age is not None and age < 1440
            else format_date(created_at) if isinstance(created_at, datetime)
            else "Unknown time"
        )
        rows.append({
            "When": relative,
            "Activity": item.get("message") or "No description",
            "Event": item.get("event_type") or "Other",
            "Method": item.get("method") or "—",
            "Confidence": (
                f"{float(item['confidence']):.0%}"
                if item.get("confidence") is not None else "—"
            ),
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
