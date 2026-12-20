"""Dashboard Streamlit view."""

from datetime import date, datetime, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st
from expense_config.settings import (
    DAILY_SPENDING_AVERAGE_DAYS,
    DASHBOARD_DEFAULT_RANGE_DAYS,
    DASHBOARD_INSIGHT_LIMIT,
    DASHBOARD_QUICK_RANGES,
    DASHBOARD_TOP_MERCHANTS,
)

from expense_ai.insights.insight_engine import InsightEngine
from expense_ai.ui.cache import (
    cached_transaction_frame,
    current_data_version,
    get_cached_transactions,
)
from expense_ai.ui.components import (
    empty_state,
    format_gbp,
    metric_card,
    page_header,
    safe_call,
)
from expense_ai.ui.month_selector import (
    current_month_is_partial,
    monthly_category_spending,
)
from expense_ai.ui.theme import PALETTE, category_color

CHART_CONFIG = {
    "displaylogo": False,
    "modeBarButtonsToRemove": ["lasso2d", "select2d"],
    "responsive": True,
}
CUSTOM_RANGE_LABEL = "Custom"


def render(service: object) -> None:
    """Render spending KPIs, filters, charts, and data-backed insights."""
    page_header(
        "Dashboard",
        "A clear view of where your money goes and where you could save.",
        ":material/dashboard:",
    )
    transactions = safe_call(
        "Loading transactions", get_cached_transactions, service
    ) or []
    if not transactions:
        empty_state(
            "📊",
            "No transactions yet",
            "Load synthetic demo data to see spending patterns and practical insights.",
            "Open settings",
            lambda: st.switch_page("pages/settings.py"),
        )
        return

    frame = cached_transaction_frame(current_data_version())
    frame = frame.rename(columns={
        "merchant_clean": "merchant",
    })
    frame["location"] = frame["location"].fillna("Unknown")
    frame = frame[
        ["timestamp", "amount", "category", "merchant", "location"]
    ].copy()
    frame["timestamp"] = pd.to_datetime(frame["timestamp"])
    now = service.clock()
    _render_kpis(service, transactions, frame, now)
    if current_month_is_partial(now):
        st.caption(f"{now:%B %Y} is a partial month.")

    minimum_date = frame["timestamp"].dt.date.min()
    maximum_date = min(frame["timestamp"].dt.date.max(), now.date())
    default_range = f"{DASHBOARD_DEFAULT_RANGE_DAYS} days"
    st.session_state.setdefault("dashboard_quick_range", default_range)
    if "dashboard_date_range" not in st.session_state:
        st.session_state["dashboard_date_range"] = _quick_range_dates(
            default_range, minimum_date, maximum_date
        )
    st.radio(
        "Quick range",
        options=[*DASHBOARD_QUICK_RANGES, CUSTOM_RANGE_LABEL],
        horizontal=True,
        key="dashboard_quick_range",
        on_change=_apply_quick_range,
        args=(minimum_date, maximum_date),
    )
    columns = st.columns([1.5, 1])
    with columns[0]:
        date_range = st.date_input(
            "Date range",
            min_value=minimum_date,
            max_value=maximum_date,
            key="dashboard_date_range",
            on_change=_mark_custom_range,
            help="Choose the transactions included in the dashboard.",
        )
    with columns[1]:
        categories = sorted(frame["category"].dropna().unique())
        selected_categories = st.multiselect(
            "Categories",
            categories,
            placeholder="All categories",
            help="Limit the charts to selected categories.",
            key="dashboard_categories",
        )
    if not isinstance(date_range, (tuple, list)) or len(date_range) != 2:
        start_date, end_date = minimum_date, maximum_date
    else:
        start_date, end_date = date_range
    filtered = frame[
        (frame["timestamp"].dt.date >= start_date)
        & (frame["timestamp"].dt.date <= end_date)
    ]
    if selected_categories:
        filtered = filtered[filtered["category"].isin(selected_categories)]
    if filtered.empty:
        with st.container(border=True):
            st.markdown("### 🔎 No transactions match these filters")
            st.write("Try a wider date range or clear the selected categories.")
            st.button("Clear filters", on_click=_clear_filters)
        return

    _render_charts(filtered, start_date, end_date)
    safe_call(
        "Calculating dashboard insights", _render_ai_insights, transactions, now
    )


def _render_kpis(
    service: object,
    transactions: list[object],
    frame: pd.DataFrame,
    now: datetime,
) -> None:
    """Show five current, data-backed summary metrics."""
    month = now.strftime("%Y-%m")
    current_total, previous_total, month_delta = _month_spend_comparison(
        frame, now
    )
    category_totals = frame.groupby("category")["amount"].sum()
    largest_category = (
        str(category_totals.idxmax()) if not category_totals.empty else "—"
    )
    pending = safe_call("Loading inbox questions", service.get_pending_questions)
    pending_count = len(pending) if pending is not None else 0
    budgets = safe_call("Loading budgets", service.get_budgets, month) or {}
    monthly_spend = monthly_category_spending(transactions, month)
    on_track = sum(
        monthly_spend.get(category, 0.0) <= limit
        for category, limit in budgets.items()
    )
    budget_value = f"{on_track} of {len(budgets)} on track" if budgets else "Not set"

    metrics = st.columns(5)
    with metrics[0]:
        metric_card("Total spend", format_gbp(float(frame["amount"].sum())))
    with metrics[1]:
        metric_card(
            "This month",
            format_gbp(current_total),
            delta=(
                f"{_format_signed_gbp(month_delta)} vs same days last month"
                if previous_total else None
            ),
            help="Compares spend through today with the same calendar days last month.",
            delta_color="inverse",
        )
    with metrics[2]:
        metric_card(
            "Biggest category",
            largest_category,
            help=(
                format_gbp(float(category_totals.get(largest_category, 0.0)))
                if largest_category != "—" else "No category data"
            ),
        )
    with metrics[3]:
        metric_card("Pending questions", str(pending_count))
        if pending_count and st.button("Open inbox", key="dashboard-open-inbox"):
            st.switch_page("pages/inbox.py")
    with metrics[4]:
        metric_card("Budget health", budget_value)
        if not budgets:
            if st.button("Set a budget", key="dashboard-set-budget"):
                st.switch_page("pages/budgets.py")


def _month_spend_comparison(
    frame: pd.DataFrame, now: datetime
) -> tuple[float, float, float]:
    """Compare current-month spend with the same days of the previous month."""
    previous_month = now.replace(day=1) - timedelta(days=1)
    timestamps = frame["timestamp"]
    current_mask = (
        (timestamps.dt.year == now.year)
        & (timestamps.dt.month == now.month)
        & (timestamps.dt.day <= now.day)
    )
    previous_mask = (
        (timestamps.dt.year == previous_month.year)
        & (timestamps.dt.month == previous_month.month)
        & (timestamps.dt.day <= now.day)
    )
    current_total = float(frame.loc[current_mask, "amount"].sum())
    previous_total = float(frame.loc[previous_mask, "amount"].sum())
    return current_total, previous_total, current_total - previous_total


def _quick_range_dates(
    selected_range: str,
    minimum_date: date,
    maximum_date: date,
) -> tuple[date, date]:
    days = DASHBOARD_QUICK_RANGES[selected_range]
    start = minimum_date if days is None else max(
        minimum_date, maximum_date - timedelta(days=days - 1)
    )
    return start, maximum_date


def _apply_quick_range(
    minimum_date: date, maximum_date: date
) -> None:
    """Always replace the custom range when a quick range is selected."""
    selected_range = st.session_state.get("dashboard_quick_range")
    if selected_range in DASHBOARD_QUICK_RANGES:
        st.session_state["dashboard_date_range"] = _quick_range_dates(
            selected_range, minimum_date, maximum_date
        )


def _mark_custom_range() -> None:
    """Mark the quick-range control as custom after manual date selection."""
    st.session_state["dashboard_quick_range"] = CUSTOM_RANGE_LABEL


def _format_signed_gbp(value: float) -> str:
    """Format a signed delta with the sign before the currency symbol."""
    sign = "+" if value >= 0 else ""
    return sign + format_gbp(value)


def _render_charts(
    frame: pd.DataFrame,
    start_date: date,
    end_date: date,
) -> None:
    """Render category, time, merchant, and location charts consistently."""
    st.subheader("Spending patterns")
    category_fig, spending_fig, merchant_fig, location_fig = (
        _build_dashboard_charts(frame, start_date, end_date)
    )
    charts = [
        (category_fig, "Share of filtered spending by category."),
        (spending_fig, "Daily totals and a rolling seven-day average."),
        (merchant_fig, "The ten merchants with the highest filtered spend."),
        (location_fig, "Filtered spend grouped by recorded location."),
    ]
    for index in range(0, len(charts), 2):
        left, right = st.columns(2)
        for column, (chart, caption) in zip(
            (left, right), charts[index:index + 2], strict=True
        ):
            column.plotly_chart(chart, use_container_width=True, config=CHART_CONFIG)
            column.caption(caption)


def _build_dashboard_charts(
    frame: pd.DataFrame,
    start_date: date,
    end_date: date,
) -> tuple[object, object, object, object]:
    """Build dashboard charts with currency-aware hover values."""
    category_totals = (
        frame.groupby("category", as_index=False)["amount"].sum()
        .sort_values("amount", ascending=False)
    )
    total = float(category_totals["amount"].sum())
    category_fig = px.pie(
        category_totals,
        names="category",
        values="amount",
        hole=0.62,
        title="Spending by category",
        color="category",
        color_discrete_map={
            category: category_color(category)
            for category in category_totals["category"]
        },
    )
    category_fig.update_traces(
        hovertemplate="%{label}: £%{value:,.2f}<extra></extra>"
    )
    category_fig.update_layout(
        annotations=[{
            "text": format_gbp(total),
            "x": 0.5,
            "y": 0.5,
            "showarrow": False,
            "font": {"size": 16},
        }]
    )

    daily = (
        frame.assign(day=frame["timestamp"].dt.floor("D"))
        .groupby("day", as_index=False)["amount"].sum()
        .set_index("day")
    )
    complete_days = pd.date_range(start_date, end_date, freq="D")
    daily = daily.reindex(complete_days, fill_value=0).rename_axis("day")
    daily["rolling_average"] = daily["amount"].rolling(
        DAILY_SPENDING_AVERAGE_DAYS, min_periods=1
    ).mean()
    spending_fig = px.area(
        daily.reset_index(),
        x="day",
        y="amount",
        title=(
            "Daily spending with a "
            f"{DAILY_SPENDING_AVERAGE_DAYS}-day average"
        ),
        labels={"day": "Date", "amount": "Spend (£)"},
    )
    spending_fig.update_traces(
        hovertemplate="£%{y:,.2f}<extra></extra>"
    )
    spending_fig.add_scatter(
        x=daily.index,
        y=daily["rolling_average"],
        name=f"{DAILY_SPENDING_AVERAGE_DAYS}-day average",
        mode="lines",
        line={"color": PALETTE["primary"], "width": 2},
        hovertemplate=(
            f"£%{{y:,.2f}}<extra>{DAILY_SPENDING_AVERAGE_DAYS}-day average</extra>"
        ),
    )

    merchants = (
        frame.groupby("merchant", as_index=False)["amount"].sum()
        .nlargest(DASHBOARD_TOP_MERCHANTS, "amount")
        .sort_values("amount")
    )
    merchant_fig = px.bar(
        merchants,
        x="amount",
        y="merchant",
        orientation="h",
        title="Top merchants",
        labels={"merchant": "Merchant", "amount": "Spend (£)"},
    )
    merchant_fig.update_traces(
        hovertemplate="£%{x:,.2f}<extra></extra>"
    )
    locations = (
        frame.groupby("location", as_index=False)["amount"].sum()
        .sort_values("amount", ascending=True)
    )
    location_fig = px.bar(
        locations,
        x="amount",
        y="location",
        orientation="h",
        title="Spending by location",
        labels={"location": "Location", "amount": "Spend (£)"},
    )
    location_fig.update_traces(
        hovertemplate="£%{x:,.2f}<extra></extra>"
    )
    return category_fig, spending_fig, merchant_fig, location_fig


def _render_ai_insights(transactions: list[object], now: datetime) -> None:
    """Show a short strip of actionable suggestions based on stored activity."""
    engine = InsightEngine(now=now)
    suggestions = engine.savings_suggestions(transactions)
    subscriptions = engine.subscription_costs(transactions)
    takeaway = engine.takeaway_trend(transactions)
    cards: list[tuple[str, str]] = []
    if suggestions:
        suggestion = suggestions[0]
        cards.append((
            f"Review {suggestion['category']}",
            str(suggestion["explanation"]),
        ))
    if subscriptions:
        subscription = subscriptions[0]
        cards.append((
            f"Review {subscription['merchant']}",
            (
                f"About {format_gbp(float(subscription['monthly_cost']))} monthly "
                f"({format_gbp(float(subscription['yearly_cost']))} yearly)."
            ),
        ))
    if "not enough" not in takeaway.casefold():
        cards.append(("Takeaway trend", takeaway))
    if not cards:
        return
    st.subheader("AI insights")
    for title, evidence in cards[:DASHBOARD_INSIGHT_LIMIT]:
        with st.container(border=True):
            st.markdown(f"**{title}**")
            st.caption(evidence)
    if st.button("See more in Budgets", key="dashboard-see-budgets"):
        st.switch_page("pages/budgets.py")


def _clear_filters() -> None:
    """Restore the dashboard's default filter state."""
    st.session_state.pop("dashboard_categories", None)
    st.session_state.pop("dashboard_date_range", None)
    st.session_state["dashboard_quick_range"] = (
        f"{DASHBOARD_DEFAULT_RANGE_DAYS} days"
    )
    st.rerun()
