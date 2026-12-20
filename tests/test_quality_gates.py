"""Tests for package contents and cross-platform quality gates."""

import subprocess
import sys
import tomllib
from pathlib import Path
from zipfile import ZipFile

from scripts.check_tracked_artifacts import forbidden_tracked_files

ROOT = Path(__file__).resolve().parents[1]


def test_built_wheel_contains_packaged_default_rules(tmp_path: Path) -> None:
    wheelhouse = tmp_path / "wheelhouse"
    wheelhouse.mkdir()
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            str(ROOT),
            "--no-deps",
            "--wheel-dir",
            str(wheelhouse),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    wheel = next(wheelhouse.glob("*.whl"))

    with ZipFile(wheel) as archive:
        assert "expense_config/default_rules.json" in archive.namelist()


def test_ci_runs_python_matrix_lint_and_artifact_gate() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )

    assert 'python-version: ["3.11", "3.13"]' in workflow
    assert "ruff check ." in workflow
    assert "scripts/check_tracked_artifacts.py" in workflow


def test_tracked_artifact_gate_rejects_generated_data() -> None:
    files = [
        "data/local.db",
        "models/category.joblib",
        ".env",
        "build/expense_ai.egg-info/PKG-INFO",
        "src/expense_ai/app.py",
    ]

    assert forbidden_tracked_files(files) == files[:4]


def test_ruff_and_pytest_warning_policy_are_explicit() -> None:
    with (ROOT / "pyproject.toml").open("rb") as source:
        config = tomllib.load(source)
    selected_rules = config["tool"]["ruff"]["lint"]["select"]
    pytest_ini = (ROOT / "pytest.ini").read_text(encoding="utf-8")

    assert {"I", "B"}.issubset(selected_rules)
    assert any(
        line.startswith("    ignore:(?s).*Deprecated since `altair=5\\.5\\.0`")
        and "AltairDeprecationWarning" in line
        for line in pytest_ini.splitlines()
    )
    assert any(
        line.startswith(
            "    ignore:^Implicitly cleaning up <TemporaryDirectory '.+'>:"
        )
        and line.endswith(":ResourceWarning")
        for line in pytest_ini.splitlines()
    )
