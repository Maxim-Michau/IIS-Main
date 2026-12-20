"""Count and optionally update the prose word count in README.md."""

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_README = ROOT / "README.md"
COUNT_PREFIX = "Prose word count:"
WORD_PATTERN = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")


def prose_word_count(text: str) -> int:
    """Count prose words, excluding headings, tables, code, and count lines."""
    prose_lines = []
    in_code_block = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_code_block = not in_code_block
            continue
        if (
            in_code_block
            or not line.strip()
            or line.lstrip().startswith("#")
            or line.lstrip().startswith("|")
            or line.startswith(COUNT_PREFIX)
        ):
            continue
        line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        line = re.sub(r"`[^`]*`", "", line)
        prose_lines.append(line)
    return len(WORD_PATTERN.findall("\n".join(prose_lines)))


def count_line(count: int) -> str:
    """Describe the exact token scope displayed near the README title."""
    return (
        f"{COUNT_PREFIX} {count} words (prose paragraphs and list items; "
        "excludes headings, tables, fenced code, inline code, link destinations, "
        "and this line)."
    )


def update_count(path: Path) -> str:
    """Write the computed count directly below the first title heading."""
    text = path.read_text(encoding="utf-8")
    line = count_line(prose_word_count(text))
    lines = [
        item for item in text.splitlines()
        if not item.startswith(COUNT_PREFIX)
    ]
    if lines and lines[0].startswith("# "):
        lines.insert(1, line)
    else:
        lines.insert(0, line)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return line


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("readme", nargs="?", type=Path, default=DEFAULT_README)
    parser.add_argument(
        "--update",
        action="store_true",
        help="rewrite the count line directly below the title",
    )
    arguments = parser.parse_args()
    if arguments.update:
        result = update_count(arguments.readme)
    else:
        result = count_line(
            prose_word_count(arguments.readme.read_text(encoding="utf-8"))
        )
    print(result)


if __name__ == "__main__":
    main()
