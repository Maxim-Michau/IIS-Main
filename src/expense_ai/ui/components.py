"""Shared Streamlit components and safe service invocation."""

from collections.abc import Callable
from datetime import date, datetime
import html
import logging
import os
from pathlib import Path
from logging.handlers import RotatingFileHandler
from typing import TypeVar

import streamlit as st

from expense_config.settings import (
    CONFIDENCE_HIGH_THRESHOLD,
    CONFIDENCE_LOW_THRESHOLD,
    LOG_BACKUP_COUNT,
    LOG_MAX_BYTES,
    ROOT_DIR,
)
from expense_ai.ui.theme import PALETTE

T = TypeVar("T")
logger = logging.getLogger("expense_ai.ui")


class _CallFailed:
    """Falsey marker distinguishing a failed call from a successful None result."""

    def __bool__(self) -> bool:
        return False


SAFE_CALL_FAILED = _CallFailed()


def _configure_logging() -> None:
    """Install one rotating application log handler."""
    if any(isinstance(handler, RotatingFileHandler) for handler in logger.handlers):
        return
    log_path = Path(ROOT_DIR) / "logs" / "app.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        log_path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s"
    ))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def safe_call(action: str, function: Callable[..., T], *args: object,
              **kwargs: object) -> T | _CallFailed:
    """Run a service call and show a safe, redacted error rather than a traceback."""
    try:
        return function(*args, **kwargs)
    except Exception as error:
        _configure_logging()
        message = str(error)
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if api_key:
            message = message.replace(api_key, "[redacted]")
        logger.error("%s failed (%s): %s", action, type(error).__name__, message)
        st.error(f"{action} could not be completed.")
        with st.expander("Details"):
            st.code(f"{type(error).__name__}: {message}")
        return SAFE_CALL_FAILED


def page_header(title: str, subtitle: str = "", icon: str | None = None) -> None:
    """Render a consistent page title and optional supporting sentence."""
    st.title(f"{icon} {title}" if icon else title)
    if subtitle:
        st.caption(subtitle)


def metric_card(
    label: str,
    value: str,
    delta: str | None = None,
    help: str | None = None,
    delta_color: str = "normal",
) -> None:
    """Render one bordered KPI tile with an optional delta and explanation."""
    with st.container(border=True):
        st.metric(
            label, value, delta=delta, delta_color=delta_color, help=help
        )


def badge(text: str, kind: str = "neutral") -> None:
    """Render a compact, escaped status badge."""
    kind_class = kind if kind in {
        "primary", "success", "warning", "danger", "neutral",
    } else "neutral"
    escaped_text = html.escape(str(text), quote=True)
    color = PALETTE[kind_class]
    st.markdown(
        f'<span style="display:inline-block;padding:3px 9px;border-radius:999px;'
        f'background:{color}18;color:{color};font-size:.82rem;font-weight:600">'
        f"{escaped_text}</span>",
        unsafe_allow_html=True,
    )


def confidence_meter(value: float) -> None:
    """Show confidence as an accessible percentage and coloured progress bar."""
    bounded = min(1.0, max(0.0, float(value)))
    if bounded < CONFIDENCE_LOW_THRESHOLD:
        color = PALETTE["danger"]
    elif bounded < CONFIDENCE_HIGH_THRESHOLD:
        color = PALETTE["warning"]
    else:
        color = PALETTE["success"]
    st.markdown(
        f'<div role="meter" aria-label="Confidence {bounded:.0%}" '
        f'aria-valuenow="{bounded:.2f}" aria-valuemin="0" aria-valuemax="1" '
        f'style="height:6px;background:#E2E8F0;border-radius:999px;overflow:hidden">'
        f'<div style="width:{bounded:.0%};height:100%;background:{color}"></div>'
        f"</div><small>{bounded:.0%} confidence</small>",
        unsafe_allow_html=True,
    )


def method_chip(method: str) -> None:
    """Render a labelled method chip with a plain-language tooltip."""
    methods = {
        "LEARNED": ("Learned", "Based on answers you gave for this merchant."),
        "RULE": ("Rule", "A known merchant pattern matched this transaction."),
        "FUZZY": ("Similar merchant", "A similar confirmed merchant was found."),
        "ML": ("Machine learning", "A trained model compared merchant patterns."),
        "CONTEXT": ("Context", "Bank category and transaction history informed this."),
        "RECURRENCE": ("Recurring pattern", "Similar payments appear on a schedule."),
        "LLM": ("AI assistant", "An optional language model suggested this category."),
        "USER": ("Your answer", "You confirmed or corrected this category."),
    }
    label, tooltip = methods.get(
        str(method).upper(), ("Other", "No categorisation method was recorded.")
    )
    safe_label = html.escape(label, quote=True)
    safe_tooltip = html.escape(tooltip, quote=True)
    st.markdown(
        f'<span title="{safe_tooltip}" style="display:inline-block;padding:3px 9px;'
        f'border:1px solid #CBD5E1;border-radius:999px;color:#334155;'
        f'font-size:.82rem">{safe_label}</span>',
        unsafe_allow_html=True,
    )


def empty_state(
    icon: str, title: str, body: str, action_label: str | None = None,
    on_click: Callable[[], object] | None = None,
) -> None:
    """Render an empty state and an optional safe action."""
    with st.container(border=True):
        st.markdown(f"### {icon} {title}")
        st.write(body)
        if action_label and on_click:
            if st.button(action_label, type="primary"):
                safe_call(action_label, on_click)


def confirm_dialog(
    title: str, message: str, confirm_label: str,
    on_confirm: Callable[[], object],
) -> None:
    """Ask for confirmation in a dialog, with a checkbox fallback."""
    if hasattr(st, "dialog"):
        if st.button(f"{confirm_label}…"):
            @st.dialog(title)
            def confirmation() -> None:
                st.write(message)
                if st.button("Cancel", key=f"{confirm_label}-cancel"):
                    return
                if st.button(confirm_label, type="primary",
                              key=f"{confirm_label}-confirm"):
                    safe_call(confirm_label, on_confirm)

            confirmation()
        return
    confirmed = st.checkbox(f"Confirm: {message}")
    if st.button(confirm_label, disabled=not confirmed):
        safe_call(confirm_label, on_confirm)


def format_gbp(value: float) -> str:
    """Format a monetary value consistently as UK pounds."""
    amount = float(value)
    return f"-£{abs(amount):,.2f}" if amount < 0 else f"£{amount:,.2f}"


def status_progress(value: float, label: str, kind: str) -> None:
    """Render a colour-coded progress bar with an accessible text status."""
    bounded = min(1.0, max(0.0, float(value)))
    color = PALETTE.get(kind, PALETTE["neutral"])
    safe_label = html.escape(label, quote=True)
    st.markdown(
        f'<div role="progressbar" aria-label="{safe_label}" '
        f'aria-valuenow="{bounded:.2f}" aria-valuemin="0" aria-valuemax="1" '
        f'style="height:10px;background:#E2E8F0;border-radius:999px;overflow:hidden">'
        f'<div style="width:{bounded:.0%};height:100%;background:{color}"></div>'
        f"</div><small>{safe_label}</small>",
        unsafe_allow_html=True,
    )


def format_date(value: datetime | date | None) -> str:
    """Format a date or timestamp for compact transaction details."""
    return value.strftime("%a %d %b, %H:%M") if isinstance(value, datetime) else (
        value.strftime("%a %d %b") if isinstance(value, date) else ""
    )
