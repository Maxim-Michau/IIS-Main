"""Prepare the local synthetic demo database and print the app command."""

from expense_config import settings
from expense_ai.services.app_service import AppService
from expense_ai.services.pipeline_factory import build_pipeline
from expense_ai.sources.synthetic import SyntheticBankSource
from expense_ai.storage.database import create_database


def bootstrap() -> tuple[int, bool]:
    """Create the database, populate it when empty, and train when possible."""
    engine = create_database(settings.DATABASE_URL)
    service = AppService(engine, build_pipeline(settings))
    if service.get_transactions(limit=1):
        created = 0
    else:
        created = len(service.ingest_all(
            SyntheticBankSource().fetch_transactions()
        ))
    trained = service.train_ml_if_ready()
    print("Run the app with: streamlit run src/expense_ai/ui/app.py")
    return created, trained


if __name__ == "__main__":
    bootstrap()
