"""Shared runtime resources for the Streamlit entry point and pages."""

import streamlit as st

from expense_config import settings
from expense_ai.services.app_service import AppService
from expense_ai.services.pipeline_factory import build_pipeline
from expense_ai.storage.database import create_database


@st.cache_resource
def get_service() -> AppService:
    """Create one shared application service per Streamlit process."""
    engine = create_database(settings.DATABASE_URL)
    return AppService(engine, build_pipeline(settings))
