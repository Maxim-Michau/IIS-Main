"""Tests for the documented README word-count convention."""

from pathlib import Path

from scripts.readme_wordcount import count_line, prose_word_count, update_count


def test_prose_word_count_excludes_markdown_structure_and_inline_code() -> None:
    text = """# Heading

A short paragraph with [linked words](https://example.test) and `inline code`.
- A list item, too!
| Table row |

```python
ignored sample
```
"""

    assert prose_word_count(text) == 11


def test_update_places_reproducible_count_below_title(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text("# Title\n\nA prose sentence.\n", encoding="utf-8")

    line = update_count(readme)

    assert readme.read_text(encoding="utf-8").splitlines()[1] == line
    assert line.startswith("Prose word count: 3 words")


def test_readme_count_is_current_and_stage_seven_uses_real_commit() -> None:
    readme = Path(__file__).resolve().parents[1] / "README.md"
    text = readme.read_text(encoding="utf-8")
    lines = text.splitlines()

    assert lines[1] == count_line(prose_word_count(text))
    assert (
        "[2aac043](https://github.com/Maxim-Michau/IIS-Main/commit/"
        "2aac0437bedb657ef20fbef09208338d687609f9)"
    ) in text
    assert "Stage 7 · Evidence | This revision" not in text
