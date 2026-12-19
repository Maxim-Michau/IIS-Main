"""Tests for shared UI safeguards."""

from contextlib import nullcontext
from unittest.mock import patch

from expense_ai.ui.components import SAFE_CALL_FAILED, safe_call


def test_safe_call_returns_success_and_redacts_errors(monkeypatch) -> None:
    """Service exceptions become a safe marker and never show configured keys."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "example-test-key")
    assert safe_call("Running action", lambda: "done") == "done"

    def fail() -> None:
        raise RuntimeError("failed with example-test-key")

    with (
        patch("expense_ai.ui.components._configure_logging"),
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
