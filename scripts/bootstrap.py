"""Prepare the local synthetic demo database and print the app command."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, "") and str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from expense_config import settings  # noqa: E402

from expense_ai.services.app_service import AppService  # noqa: E402
from expense_ai.services.pipeline_factory import build_pipeline  # noqa: E402
from expense_ai.sources.synthetic import SyntheticBankSource  # noqa: E402
from expense_ai.storage.database import create_database  # noqa: E402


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
    training = service.train_ml_if_ready()
    if not training.trained:
        print(f"ML not trained: {training.reason}")
    print("Run the app with: streamlit run src/expense_ai/ui/app.py")
    return created, training.trained


if __name__ == "__main__":
    bootstrap()
