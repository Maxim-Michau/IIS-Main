"""Session-scoped flash messages shared by Streamlit pages."""

import streamlit as st


def flash(message: str, kind: str = "success") -> None:
    """Queue a user message so it survives a page rerun."""
    if kind not in {"success", "info", "warning", "error"}:
        raise ValueError("Flash message kind must be success, info, warning or error.")
    messages = list(st.session_state.get("flash_messages", []))
    messages.append((message, kind))
    st.session_state.flash_messages = messages


def show_flash() -> None:
    """Display and clear queued messages at the top of the current page."""
    messages = st.session_state.pop("flash_messages", [])
    for message, kind in messages:
        if kind == "success":
            st.toast(message)
        else:
            getattr(st, kind)(message)
