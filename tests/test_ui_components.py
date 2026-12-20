"""Tests for shared UI safeguards."""

from contextlib import nullcontext
from datetime import datetime
from unittest.mock import patch

import plotly.io as pio

from expense_ai.ui.components import (
    SAFE_CALL_FAILED,
    badge,
    confidence_meter,
    format_date,
    format_gbp,
    safe_call,
    status_progress,
)
from expense_ai.ui.flash import flash, show_flash
from expense_ai.ui.theme import PALETTE, category_color


def test_safe_call_returns_success_and_redacts_errors(monkeypatch) -> None:
    """Service exceptions become a safe marker and never show configured keys."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "example-test-key")
    assert safe_call("Running action", lambda: "done") == "done"

    def fail() -> None:
        raise RuntimeError("failed with example-test-key")

    with (
        patch("expense_ai.ui.components.configure_logging"),
        patch("expense_ai.ui.components.logger.error") as log_error,
        patch("expense_ai.ui.components.st.error") as show_error,
        patch("expense_ai.ui.components.st.expander", return_value=nullcontext()),
        patch("expense_ai.ui.components.st.code") as show_details,
    ):
        result = safe_call("Running action", fail)

    assert result is SAFE_CALL_FAILED
    log_message = str(log_error.call_args)
    detail_message = str(show_details.call_args)
    assert "example-test-key" not in log_message
    assert "example-test-key" not in detail_message
    show_error.assert_called_once()


def test_shared_formatters_and_plotly_theme() -> None:
    """Monetary/date formatters and chart defaults share the product style."""
    assert format_gbp(1234.5) == "£1,234.50"
    assert format_date(datetime(2026, 11, 24, 14, 5)) == "Tue 24 Nov, 14:05"
    assert pio.templates.default == "expense_ai"
    assert len(PALETTE["categorical"]) == 10
    assert format_gbp(-12.0) == "-£12.00"


def test_badges_escape_user_supplied_html() -> None:
    """Unsafe merchant/category text is encoded before HTML rendering."""
    with patch("expense_ai.ui.components.st.markdown") as render:
        badge('<img src=x onerror="alert(1)">', "success")

    markup = render.call_args.args[0]
    assert "<img" not in markup
    assert "&lt;img" in markup
    render.assert_called_once_with(markup, unsafe_allow_html=True)


def test_confidence_meter_uses_accessible_percentage_and_status_colour() -> None:
    """Confidence meter clamps invalid bounds and renders the right colour."""
    with patch("expense_ai.ui.components.st.markdown") as render:
        confidence_meter(1.5)

    markup = render.call_args.args[0]
    assert 'aria-label="Confidence 100%"' in markup
    assert PALETTE["success"] in markup


def test_status_progress_escapes_its_accessible_label() -> None:
    """Budget status labels remain safe while the bar carries a semantic colour."""
    with patch("expense_ai.ui.components.st.markdown") as render:
        status_progress(0.9, "<Over budget>", "danger")

    markup = render.call_args.args[0]
    assert 'aria-label="&lt;Over budget&gt;"' in markup
    assert PALETTE["danger"] in markup


def test_category_colours_are_stable_across_charts() -> None:
    """Known and custom category colours remain stable across render sessions."""
    assert category_color("Groceries") == category_color("Groceries")
    assert category_color("Groceries") != category_color("Shopping")
    assert category_color("Society") == category_color("Society")


def test_success_flashes_are_toast_only_and_other_kinds_are_inline() -> None:
    """Success uses one toast; warning/error/info messages stay inline."""
    class SessionState(dict):
        __getattr__ = dict.__getitem__
        __setattr__ = dict.__setitem__

    with (
        patch("expense_ai.ui.flash.st.toast") as toast,
        patch("expense_ai.ui.flash.st.success") as success,
        patch("expense_ai.ui.flash.st.warning") as warning,
        patch(
            "expense_ai.ui.flash.st.session_state",
            SessionState(flash_messages=[]),
        ),
    ):
        flash("Saved.")
        show_flash()
        toast.assert_called_once_with("Saved.")
        success.assert_not_called()
        warning.assert_not_called()

    with (
        patch("expense_ai.ui.flash.st.toast") as toast,
        patch("expense_ai.ui.flash.st.warning") as warning,
        patch(
            "expense_ai.ui.flash.st.session_state",
            SessionState(flash_messages=[]),
        ),
    ):
        flash("Check this.", "warning")
        show_flash()
        toast.assert_not_called()
        warning.assert_called_once_with("Check this.")
