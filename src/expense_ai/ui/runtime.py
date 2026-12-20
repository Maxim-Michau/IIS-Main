"""Shared runtime resources for the Streamlit entry point and pages."""

import logging
from collections.abc import Callable
from time import perf_counter

import streamlit as st
from expense_config import settings

from expense_ai.services.app_service import AppService
from expense_ai.services.pipeline_factory import build_pipeline
from expense_ai.storage.database import create_database
from expense_ai.ui.cache import current_data_version
from expense_ai.ui.components import SAFE_CALL_FAILED, configure_logging, safe_call
from expense_ai.ui.flash import show_flash

logger = logging.getLogger("expense_ai.ui")


@st.cache_resource
def get_service() -> AppService:
    """Create one shared application service per Streamlit process."""
    engine = create_database(settings.DATABASE_URL)
    return AppService(engine, build_pipeline(settings))


def render_page(render_view: Callable[[AppService], None]) -> None:
    """Render one routed view with shared startup and flash-message handling."""
    st.session_state.setdefault("data_version", current_data_version())
    show_flash()
    service = safe_call("Starting the application", get_service)
    if service is not SAFE_CALL_FAILED:
        started = perf_counter()
        try:
            render_view(service)
        finally:
            if settings.DEBUG_TIMINGS:
                configure_logging()
                page_name = render_view.__module__.rsplit(".", maxsplit=1)[-1]
                logger.info(
                    "Rendered %s in %.3f seconds",
                    page_name,
                    perf_counter() - started,
                )
