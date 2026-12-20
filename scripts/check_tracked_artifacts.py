"""Fail when generated databases, models, or local environment files are tracked."""

import subprocess
from pathlib import PurePosixPath


def forbidden_tracked_files(files: list[str]) -> list[str]:
    """Return repository paths matching generated-artifact deny rules."""
    forbidden = []
    for file in files:
        path = PurePosixPath(file)
        if (
            path.name.endswith((".db", ".joblib"))
            or path.name == ".env"
            or any(part.endswith(".egg-info") for part in path.parts)
        ):
            forbidden.append(file)
    return forbidden


def main() -> int:
    """Check tracked paths on Windows and POSIX using Git's NUL-delimited output."""
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        check=True,
        capture_output=True,
    )
    files = result.stdout.decode("utf-8").split("\0")
    forbidden = forbidden_tracked_files([file for file in files if file])
    if forbidden:
        print("Forbidden tracked generated artifacts:")
        print("\n".join(forbidden))
        return 1
    print("No forbidden tracked artifacts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
