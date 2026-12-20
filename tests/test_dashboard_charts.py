"""Tests for dashboard chart formatting."""

from datetime import datetime

import pandas as pd


def test_dashboard_chart_hovertemplates_use_currency_and_value_axis() -> None:
    from expense_ai.ui.views.dashboard import _build_dashboard_charts

    frame = pd.DataFrame({
        "timestamp": pd.to_datetime(["2026-03-01", "2026-03-02"]),
        "amount": [10.0, 20.0],
        "category": ["Groceries", "Shopping"],
        "merchant": ["Market", "Clothes"],
        "location": ["Bristol", "Bath"],
    })
    charts = _build_dashboard_charts(
        frame, datetime(2026, 3, 1).date(), datetime(2026, 3, 2).date()
    )
    expected_axes = ("value", "y", "x", "x")

    assert len(charts) == 4
    for chart, axis in zip(charts, expected_axes, strict=True):
        assert all(
            "£" in trace.hovertemplate and f"%{{{axis}:,.2f}}" in trace.hovertemplate
            for trace in chart.data
        )
