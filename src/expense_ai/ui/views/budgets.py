"""Budgets and persisted spending insights."""

import calendar
from datetime import datetime

import streamlit as st
from streamlit.errors import StreamlitAPIException

from expense_ai.insights.insight_engine import (
    InsightEngine,
    monthly_category_spending,
)
from expense_ai.models.categories import DEFAULT_CATEGORIES
from expense_ai.models.transaction import Transaction
from expense_ai.ui.components import (
    SAFE_CALL_FAILED,
    format_gbp,
    safe_call,
    status_progress,
)
from expense_ai.ui.cache import invalidate_data_cache
from expense_ai.ui.flash import flash
from expense_ai.ui.flash import show_flash
from expense_ai.ui.month_selector import (
    current_month_is_partial,
    select_data_month,
)
from expense_config.settings import (
    BUDGET_DEFAULT_LIMIT,
    BUDGET_MAX_LIMIT,
    BUDGET_WARNING_THRESHOLD,
)


def render(service: object) -> None:
    """Configure recurring or month-specific budgets and review insights."""
    st.title(":material/savings: Budgets")
    transactions = safe_call("Loading transactions", service.get_transactions) or []
    now = service.clock()
    month = select_data_month(transactions, "Month to view")
    if month == now.strftime("%Y-%m") and current_month_is_partial(now):
        st.caption(f"{now:%B %Y} is a partial month.")
    categories = sorted(
        set(DEFAULT_CATEGORIES) | {item.category for item in transactions}
    )
    category = st.selectbox("Category", categories, key="budget_category")
    number_key, slider_key = "new-budget-number", "new-budget-slider"
    st.session_state.setdefault(number_key, BUDGET_DEFAULT_LIMIT)
    st.session_state.setdefault(slider_key, BUDGET_DEFAULT_LIMIT)
    limit = st.number_input(
        "Monthly budget",
        min_value=0.0,
        max_value=BUDGET_MAX_LIMIT,
        step=5.0,
        format="%.2f",
        key=number_key,
        on_change=_sync_budget_limit,
        args=(number_key, slider_key),
        help="The maximum amount you plan to spend in this category.",
    )
    st.slider(
        "Quick budget selection",
        min_value=0.0,
        max_value=BUDGET_MAX_LIMIT,
        step=5.0,
        format="£%.2f",
        key=slider_key,
        on_change=_sync_budget_limit,
        args=(slider_key, number_key),
        help=f"Choose a monthly limit from £0 to {format_gbp(BUDGET_MAX_LIMIT)}.",
    )
    with st.form("add-budget-form"):
        every_month = st.checkbox(
            "Apply to every month",
            help="Recurring budgets apply automatically unless a month-specific budget overrides them.",
        )
        submitted = st.form_submit_button("Save budget", type="primary")
    if submitted:
        budget_month = "default" if every_month else month
        with st.spinner("Saving this budget…"):
            result = safe_call(
                "Saving the budget",
                service.save_budget,
                category,
                float(limit),
                budget_month,
            )
        if result is SAFE_CALL_FAILED:
            return
        invalidate_data_cache()
        applied = "every month" if budget_month == "default" else budget_month
        flash(f"Saved {format_gbp(limit)} for {category} ({applied}).")
        st.rerun()

    budgets = safe_call("Loading budgets", service.get_budgets, month) or {}
    _render_budget_cards(service, transactions, budgets, month, now)
    _render_insights(service, transactions, month)


def _sync_budget_limit(source: str, target: str) -> None:
    """Keep number and slider controls aligned within the shared range."""
    st.session_state[target] = min(
        BUDGET_MAX_LIMIT, max(0.0, float(st.session_state[source]))
    )
    st.session_state[source] = st.session_state[target]


def _render_budget_cards(
    service: object,
    transactions: list[Transaction],
    budgets: dict[str, float],
    month: str,
    now: datetime,
) -> None:
    """Render two-column budget summaries and edit/delete actions."""
    st.subheader(f"Budget health · {month}")
    if not budgets:
        st.info("No budget is configured for this month.")
        return
    monthly = monthly_category_spending(transactions, month)
    columns = st.columns(2)
    records = safe_call("Loading saved budgets", service.get_budget_records) or []
    ids_by_key = {
        (str(row["category"]), str(row["month"])): int(row["id"])
        for row in records
    }
    for index, (category, limit) in enumerate(sorted(budgets.items())):
        spent = monthly.get(category, 0.0)
        ratio = spent / limit if limit > 0 else (2.0 if spent else 0.0)
        remaining = limit - spent
        status = (
            "Over budget" if ratio > 1
            else "On track" if ratio < BUDGET_WARNING_THRESHOLD
            else "Nearly at limit"
        )
        with columns[index % 2].container(border=True):
            st.subheader(category)
            st.write(f"{format_gbp(spent)} of {format_gbp(limit)}")
            kind = (
                "danger" if ratio > 1
                else "warning" if ratio >= BUDGET_WARNING_THRESHOLD
                else "success"
            )
            status_progress(
                min(1.0, ratio),
                f"{'🔴' if ratio > 1 else '🟠' if ratio >= BUDGET_WARNING_THRESHOLD else '🟢'} {status}",
                kind,
            )
            st.caption(
                f"{format_gbp(abs(remaining))} "
                f"{'over' if remaining < 0 else 'remaining'}"
            )
            view_month = (
                month if month != "default" else now.strftime("%Y-%m")
            )
            view_year, month_number = (int(value) for value in view_month.split("-"))
            days_in_month = calendar.monthrange(view_year, month_number)[1]
            elapsed = (
                max(1, int(now.day))
                if view_month == now.strftime("%Y-%m")
                else days_in_month
            )
            projected = spent / elapsed * days_in_month
            st.caption(
                f"Estimated month-end spend: {format_gbp(projected)} "
                "(based on the current daily average)"
            )
            budget_id = ids_by_key.get((category, month)) or ids_by_key.get(
                (category, "default")
            )
            if budget_id is not None:
                edit_col, delete_col = st.columns(2)
                if edit_col.button("Edit", key=f"edit-budget-{budget_id}"):
                    _edit_budget_dialog(service, budget_id, category, limit)
                if delete_col.button("Delete", key=f"delete-budget-{budget_id}"):
                    _delete_budget_dialog(service, budget_id, category, month)


def _edit_budget_dialog(
    service: object,
    budget_id: int,
    category: str,
    current_limit: float,
) -> None:
    """Edit a saved budget in a modal dialog."""
    @st.dialog(f"Edit {category} budget")
    def dialog() -> None:
        new_limit = st.number_input(
            "Monthly limit",
            min_value=0.0,
            value=float(current_limit),
            step=5.0,
            format="%.2f",
            key=f"edit-budget-value-{budget_id}",
        )
        if st.button("Save changes", type="primary"):
            with st.spinner("Updating the budget…"):
                result = safe_call(
                    "Updating the budget",
                    service.update_budget,
                    budget_id,
                    float(new_limit),
                )
            if result is not SAFE_CALL_FAILED:
                invalidate_data_cache()
                flash(f"Updated {category} to {format_gbp(new_limit)}.")
                st.rerun()
    dialog()


def _delete_budget_dialog(
    service: object,
    budget_id: int,
    category: str,
    month: str,
) -> None:
    """Require confirmation before removing a persisted budget."""
    @st.dialog(f"Delete {category} budget?")
    def dialog() -> None:
        st.write(
            f"This removes the {category} budget for {month}. "
            "It will not delete your transactions."
        )
        cancel, confirm = st.columns(2)
        if cancel.button("Cancel"):
            st.rerun()
        if confirm.button("Delete budget", type="primary"):
            with st.spinner("Deleting the budget…"):
                result = safe_call(
                    "Deleting the budget", service.delete_budget, budget_id
                )
            if result:
                invalidate_data_cache()
                flash(f"Deleted the {category} budget.", "info")
                st.rerun()
    dialog()


@st.fragment
def _render_insights(
    service: object, transactions: list[Transaction], month: str
) -> None:
    """Generate unique data-backed suggestions with reversible decisions."""
    show_flash()
    budgets = safe_call("Loading budgets", service.get_budgets, month) or {}
    engine = InsightEngine(
        budgets,
        service.repository.engine,
        now=service.clock(),
    )
    for title, explanation, saving in _generated_insights(
        engine, transactions, month
    ):
        engine.store_actions(title, explanation, saving)
    st.subheader("Spending insights")
    pending = safe_call(
        "Loading spending insights", service.get_pending_insights
    ) or []
    if not pending:
        st.info("No new insights to review.")
    for insight in pending:
        with st.container(border=True):
            st.subheader(str(insight["title"]))
            st.write(str(insight["explanation"]))
            saving = float(insight["estimated_monthly_saving"])
            if saving > 0:
                st.metric("Estimated monthly saving", format_gbp(saving))
            accept, dismiss = st.columns(2)
            if accept.button("Accept", key=f"accept-insight-{insight['id']}"):
                with st.spinner("Saving this insight…"):
                    result = safe_call(
                        "Accepting the insight",
                        engine.set_action_status,
                        int(insight["id"]),
                        "ACCEPTED",
                    )
                if result is not SAFE_CALL_FAILED:
                    invalidate_data_cache()
                    flash("Insight saved to Handled.")
                    _rerun_fragment()
            if dismiss.button("Dismiss", key=f"dismiss-insight-{insight['id']}"):
                with st.spinner("Dismissing this insight…"):
                    result = safe_call(
                        "Dismissing the insight",
                        engine.set_action_status,
                        int(insight["id"]),
                        "DISMISSED",
                    )
                if result is not SAFE_CALL_FAILED:
                    invalidate_data_cache()
                    flash("Insight dismissed.", "info")
                    _rerun_fragment()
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
                with st.spinner("Restoring this insight…"):
                    result = safe_call(
                        "Restoring the insight",
                        engine.set_action_status,
                        int(insight["id"]),
                        "PENDING",
                    )
                if result is not SAFE_CALL_FAILED:
                    invalidate_data_cache()
                    flash("Insight returned to your list.", "info")
                    _rerun_fragment()


def _generated_insights(
    engine: InsightEngine, transactions: list[Transaction], month: str
) -> list[tuple[str, str, float]]:
    """Convert insights into unique persistent cards."""
    if not transactions:
        return []
    cards = [("Takeaway trend", engine.takeaway_trend(transactions), 0.0)]
    year, month_number = (int(value) for value in month.split("-"))
    for warning in engine.budget_warnings(transactions, year, month_number):
        category = warning.split(":", maxsplit=1)[0]
        if "over the £" in warning:
            title = f"Over budget: {category} · {month}"
        elif "80% of your" in warning:
            title = f"Nearly at limit: {category} · {month}"
        else:
            title = f"Budget alert: {category} · {month}"
        cards.append((title, warning, 0.0))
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
                f"{item['merchant']} costs about "
                f"{format_gbp(float(item['monthly_cost']))} per month "
                f"({format_gbp(float(item['yearly_cost']))} per year). "
                "Cancel or review it if you no longer use it."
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


def _rerun_fragment() -> None:
    """Prefer a fragment update, falling back when no fragment rerun is active."""
    try:
        st.rerun(scope="fragment")
    except StreamlitAPIException:
        st.rerun()
