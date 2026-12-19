"""Canonical transaction category names and input normalisation."""

import unicodedata
from collections.abc import Iterable

from expense_config.settings import MAX_CATEGORY_LENGTH


DEFAULT_CATEGORIES = (
    "Groceries", "Eating Out", "Takeaways", "Transport", "Rent & Bills",
    "Subscriptions", "Shopping", "Entertainment", "Education",
    "Health & Fitness", "Travel", "Other",
)


def sanitize_user_text(value: str, max_length: int) -> str:
    """Trim text, remove control characters, and enforce a storage-safe length."""
    cleaned = "".join(
        character for character in value
        if unicodedata.category(character) != "Cc"
    )
    return cleaned.strip()[:max_length].strip()


def normalize_category_name(
    value: str, known_categories: Iterable[str] = DEFAULT_CATEGORIES
) -> str:
    """Trim, sanitise, cap, and case-normalise a category against known names."""
    cleaned = sanitize_user_text(value, MAX_CATEGORY_LENGTH)
    if not cleaned:
        return ""
    canonical = {
        category.casefold(): category
        for category in (*DEFAULT_CATEGORIES, *known_categories)
    }
    return canonical.get(cleaned.casefold(), cleaned)
