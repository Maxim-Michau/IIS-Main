"""Tests for the cross-platform bootstrap command."""

from datetime import datetime

from scripts import bootstrap as bootstrap_script

from expense_ai.ai.pipeline import CategorisationPipeline
from expense_ai.models.transaction import Transaction


def test_bootstrap_populates_only_an_empty_database(engine, monkeypatch, capsys):
    """Bootstrap adds synthetic rows to an empty DB and is safe to rerun."""
    monkeypatch.setattr(bootstrap_script, "create_database", lambda _: engine)
    monkeypatch.setattr(
        bootstrap_script, "build_pipeline",
        lambda settings: CategorisationPipeline([]),
    )
    monkeypatch.setattr(
        bootstrap_script.SyntheticBankSource,
        "fetch_transactions",
        lambda self: [
            Transaction(
                None, datetime(2026, 11, 1), 12.0, "TESCO", "Tesco",
                "Cambridge", true_category="Groceries",
            )
        ],
    )

    created, trained = bootstrap_script.bootstrap()
    assert created == 1
    assert trained is False
    assert "streamlit run src/expense_ai/ui/app.py" in capsys.readouterr().out

    created, _ = bootstrap_script.bootstrap()
    assert created == 0
    assert len(bootstrap_script.AppService(
        engine, CategorisationPipeline([])
    ).get_transactions()) == 1
