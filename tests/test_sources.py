"""Tests for bank data sources."""

from datetime import date
from collections import Counter

from expense_ai.sources.synthetic import SyntheticBankSource
from expense_ai.sources.open_banking import OpenBankingSource


def test_synthetic_source_is_reproducible() -> None:
    """Six-month sample data is seeded and complete."""
    fixed_end = date(2026, 6, 30)
    first = list(SyntheticBankSource(seed=42, end_date=fixed_end).fetch_transactions())
    second = list(SyntheticBankSource(seed=42, end_date=fixed_end).fetch_transactions())
    assert len(first) > 300
    assert [(row.merchant_raw, row.amount) for row in first] == [
        (row.merchant_raw, row.amount) for row in second
    ]
    assert any(row.true_category == "Rent & Bills" for row in first)
    assert min(row.timestamp.date() for row in first) == date(2026, 1, 1)
    assert max(row.timestamp.date() for row in first) == fixed_end
    assert [row.timestamp for row in first] == sorted(row.timestamp for row in first)

    entertainment_mccs = {
        row.mcc for row in first
        if row.true_category == "Entertainment" and row.mcc
    }
    food_mccs = {
        row.mcc for row in first
        if row.true_category in {"Eating Out", "Takeaways"} and row.mcc
    }
    assert entertainment_mccs
    assert food_mccs
    assert entertainment_mccs.isdisjoint(food_mccs)
    marketplaces = [
        row for row in first
        if row.merchant_clean in {"Amazon", "paypal unknown"}
    ]
    assert any(row.mcc is None for row in marketplaces)
    assert {
        row.mcc for row in marketplaces if row.mcc
    } <= {"5999", "4829"}

    location_counts = Counter(row.location for row in first if row.location)
    assert location_counts["Birmingham"] == max(location_counts.values())
    assert set(location_counts) <= {
        "Birmingham", "Coventry", "Solihull", "Manchester", "London", "Liverpool"
    }


def test_synthetic_source_defaults_to_today() -> None:
    """The generated window ends on today's date unless a fixed date is supplied."""
    transactions = list(SyntheticBankSource(seed=42).fetch_transactions())
    assert max(item.timestamp.date() for item in transactions) == date.today()


def test_synthetic_scenarios_produce_unseen_merchants_and_trip_locations() -> None:
    """Scenario generation changes merchants and locations rather than filtering."""
    known = list(SyntheticBankSource(
        seed=42, months=1, end_date=date(2026, 6, 30)
    ).fetch_transactions())
    new_merchants = list(SyntheticBankSource(
        seed=42, months=1, end_date=date(2026, 6, 30),
        scenario="new_merchants",
    ).fetch_transactions())
    holiday_trip = list(SyntheticBankSource(
        seed=42, months=1, end_date=date(2026, 6, 30),
        scenario="holiday_trip",
    ).fetch_transactions())

    known_merchants = {item.merchant_clean for item in known}
    assert new_merchants
    assert all(item.merchant_clean not in known_merchants for item in new_merchants)
    assert any(
        "PAYPAL *" in item.merchant_raw or "SQ *" in item.merchant_raw
        or any(char.isdigit() for char in item.merchant_raw)
        for item in new_merchants
    )
    assert holiday_trip
    assert all(item.location in {"Manchester", "London", "Liverpool"} for item in holiday_trip)


def test_open_banking_is_not_implemented() -> None:
    """Real bank access is deliberately disabled."""
    try:
        OpenBankingSource().fetch_transactions()
        assert False
    except NotImplementedError:
        assert True
