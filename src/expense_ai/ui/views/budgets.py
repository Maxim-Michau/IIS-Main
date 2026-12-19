"""Budgets and persisted spending insights."""

import streamlit as st

from expense_ai.insights.insight_engine import InsightEngine
from expense_ai.models.transaction import Transaction
from expense_ai.ui.components import SAFE_CALL_FAILED, safe_call


DEFAULT_CATEGORIES = [
    "Groceries", "Eating Out", "Takeaways", "Transport", "Rent & Bills",
    "Subscriptions", "Shopping", "Entertainment", "Education",
    "Health & Fitness", "Travel", "Other",
]


def render(service: object) -> None:
    """Configure budgets and render persisted insight cards."""
    st.header("Budgets")
    transactions = safe_call("Loading transactions", service.get_transactions) or []
    from expense_ai.ui.month_selector import (
        current_month_is_partial, render_budget_progress, select_data_month,
    )

    now = service.clock()
    month = select_data_month(transactions, "Month to view")
    if month == now.strftime("%Y-%m") and current_month_is_partial(now):
        st.caption(f"{now:%B %Y} is partial.")
    categories = sorted(
        set(DEFAULT_CATEGORIES) | {item.category for item in transactions}
    )
    message = st.session_state.pop("budget_message", None)
    if message:
        st.success(message)

    st.subheader("Add or update a budget")
    with st.form("add-budget-form"):
        category = st.selectbox("Category", categories, key="budget_category")
        limit = st.number_input(
            "Monthly budget (GBP)", min_value=0.0, value=100.0
        )
        period_options = ["Every month"]
        if month != "default":
            period_options.append("Specific month")
        period = st.radio("Budget applies", period_options, horizontal=True)
        submitted = st.form_submit_button("Save budget")
    if submitted:
        budget_month = "default" if period == "Every month" else month
        if safe_call(
            "Saving the budget", service.save_budget, category, float(limit),
            budget_month,
        ) is SAFE_CALL_FAILED:
            return
        applied = "every month" if budget_month == "default" else budget_month
        st.session_state.budget_message = (
            f"Saved GBP {limit:.2f} for {category} ({applied})."
        )
        st.rerun()

    render_budget_progress(
        transactions,
        safe_call("Loading budgets", service.get_budgets, month) or {},
        month,
    )
    _render_saved_budgets(service)
    _render_insights(service, transactions, month)


def _render_saved_budgets(service: object) -> None:
    """List stored budget rows with edit and delete controls."""
    records = safe_call("Loading saved budgets", service.get_budget_records) or []
    st.subheader("Saved budgets")
    if not records:
        st.info("No saved budgets yet.")
        return
    selected_id = st.selectbox(
        "Budget to edit",
        [int(row["id"]) for row in records],
        format_func=lambda budget_id: next(
            f"{row['category']} · {row['month']} · GBP {row['monthly_limit']:.2f}"
            for row in records if row["id"] == budget_id
        ),
        key="edit-budget-id",
    )
    selected = next(row for row in records if row["id"] == selected_id)
    updated_limit = st.number_input(
        "Updated monthly limit (GBP)",
        min_value=0.0,
        value=float(selected["monthly_limit"]),
        key=f"edit-budget-limit-{selected_id}",
    )
    edit_column, delete_column = st.columns(2)
    if edit_column.button("Save changes", key=f"edit-budget-{selected_id}"):
        if safe_call(
            "Updating the budget", service.update_budget,
            selected_id, float(updated_limit),
        ) is SAFE_CALL_FAILED:
            return
        st.session_state.budget_message = (
            f"Updated {selected['category']} budget to GBP {updated_limit:.2f}."
        )
        st.rerun()
    if delete_column.button("Delete budget", key=f"delete-budget-{selected_id}"):
        if not safe_call("Deleting the budget", service.delete_budget, selected_id):
            return
        st.session_state.budget_message = (
            f"Deleted {selected['category']} budget for {selected['month']}."
        )
        st.rerun()


def _render_insights(
    service: object, transactions: list[Transaction], month: str
) -> None:
    """Persist generated insights once and render only pending cards."""
    budgets = safe_call("Loading budgets", service.get_budgets, month) or {}
    engine = InsightEngine(
        budgets, service.repository.engine,
        now=service.clock(),
    )
    for title, explanation, saving in _generated_insights(engine, transactions):
        engine.store_actions(title, explanation, saving)

    st.subheader("Insights")
    for insight in safe_call(
        "Loading insights", service.get_pending_insights
    ) or []:
        with st.container(border=True):
            st.subheader(str(insight["title"]))
            st.caption(f"Status: {insight['status']}")
            st.write(str(insight["explanation"]))
            saving = float(insight["estimated_monthly_saving"])
            if saving > 0:
                st.metric("Estimated monthly saving", f"£{saving:.2f}")
            accept_column, dismiss_column = st.columns(2)
            if accept_column.button("Accept", key=f"accept-insight-{insight['id']}"):
                if safe_call(
                    "Accepting the insight", engine.set_action_status,
                    int(insight["id"]), "ACCEPTED",
                ) is SAFE_CALL_FAILED:
                    return
                st.rerun()
            if dismiss_column.button(
                "Dismiss", key=f"dismiss-insight-{insight['id']}"
            ):
                if safe_call(
                    "Dismissing the insight", engine.set_action_status,
                    int(insight["id"]), "DISMISSED",
                ) is SAFE_CALL_FAILED:
                    return
                st.rerun()

    with st.expander("Handled", expanded=False):
        handled = safe_call(
            "Loading handled insights", service.get_handled_insights
        ) or []
        if not handled:
            st.caption("Accepted and dismissed insights will appear here.")
        for insight in handled:
            st.markdown(f"**{insight['title']}** · {insight['status'].title()}")
            st.caption(str(insight["explanation"]))
            if st.button("Undo", key=f"undo-insight-{insight['id']}"):
                if safe_call(
                    "Restoring the insight", engine.set_action_status,
                    int(insight["id"]), "PENDING",
                ) is SAFE_CALL_FAILED:
                    return
                st.rerun()


def _generated_insights(
    engine: InsightEngine, transactions: list[Transaction]
) -> list[tuple[str, str, float]]:
    """Convert current data-backed calculations to unique insight titles."""
    if not transactions:
        return []
    cards = [("Takeaway trend", engine.takeaway_trend(transactions), 0.0)]
    cards.extend(
        (
            f"Anomaly: {message.split(' has ', 1)[0]}",
            message,
            0.0,
        )
        for message in engine.category_anomalies(transactions)
    )
    cards.extend(
        (
            f"Subscription: {item['merchant']}",
            (
                f"{item['merchant']} costs about £{item['monthly_cost']:.2f} per "
                f"month (£{item['yearly_cost']:.2f} per year). Cancel or review it "
                "if you no longer use it."
            ),
            float(item["monthly_cost"]),
        )
        for item in engine.subscription_costs(transactions)
    )
    cards.extend(
        (
            str(item["title"]),
            str(item["explanation"]),
            float(item["estimated_monthly_saving"]),
        )
        for item in engine.savings_suggestions(transactions)
    )
    return cards
