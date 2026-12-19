"""Shared Streamlit components and safe service invocation."""

from collections.abc import Callable
import logging
import os
from pathlib import Path
from logging.handlers import RotatingFileHandler
from typing import TypeVar

import streamlit as st

from expense_config.settings import LOG_BACKUP_COUNT, LOG_MAX_BYTES, ROOT_DIR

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
