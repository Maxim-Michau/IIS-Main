"""Seeded synthetic bank source."""

import random
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Iterable, Sequence

from expense_config.settings import SIMULATION_BATCH_INTERVAL_MINUTES

from expense_ai.models.transaction import Transaction
from expense_ai.sources.bank_source import BankSource


def select_recent_unique_transactions(
    candidates: Iterable[Transaction],
    existing: Sequence[Transaction],
    count: int,
    now: datetime,
    seed: int,
) -> list[Transaction]:
    """Choose distinct synthetic rows with fresh timestamps and no DB duplicates."""
    candidate_rows = list(candidates)
    order = random.Random(seed).sample(candidate_rows, len(candidate_rows))
    signatures = {
        (item.timestamp, item.amount, item.merchant_raw) for item in existing
    }
    selected: list[Transaction] = []
    seen_sources: set[tuple[datetime, float, str]] = set()
    for candidate_index, item in enumerate(order):
        source_signature = (item.timestamp, item.amount, item.merchant_raw)
        if source_signature in signatures or source_signature in seen_sources:
            continue
        seen_sources.add(source_signature)
        fresh = replace(
            item,
            id=None,
            timestamp=now - timedelta(
                minutes=candidate_index * SIMULATION_BATCH_INTERVAL_MINUTES
            ),
            source="SYNTHETIC",
        )
        signature = (fresh.timestamp, fresh.amount, fresh.merchant_raw)
        if signature in signatures:
            continue
        signatures.add(signature)
        selected.append(fresh)
        if len(selected) == count:
            break
    return selected


class SyntheticBankSource(BankSource):
    """Generate realistic Birmingham transactions with simulated bank MCC fields."""

    def __init__(
        self,
        seed: int = 2026,
        months: int = 6,
        end_date: date | datetime | None = None,
        scenario: str = "normal_week",
    ) -> None:
        """Initialise seeded data, date window, and optional scenario."""
        self.seed = seed
        self.months = months
        self.end_date = end_date
        self.scenario = scenario

    def fetch_transactions(self) -> Iterable[Transaction]:
        """Generate transactions from the first month through the configured end date."""
        rng = random.Random(self.seed)
        end = self.end_date or date.today()
        end_day = end.date() if isinstance(end, datetime) else end
        start_month_index = end_day.year * 12 + end_day.month - 1 - (self.months - 1)
        start = date(
            start_month_index // 12,
            start_month_index % 12 + 1,
            1,
        )
        merchants = [
            ("TESCO STORES 4521", "Tesco", "Groceries", 18.0),
            ("ALDI PAY", "Aldi", "Groceries", 24.0),
            ("SAINSBURYS S/MKT", "Sainsbury's", "Groceries", 22.0),
            ("GREGGS", "Greggs", "Eating Out", 4.5),
            ("COSTA COFFEE", "Costa", "Eating Out", 5.0),
            ("SQ *DOUGHBALLS BHAM", "Doughballs", "Eating Out", 16.0),
            ("UBER EATS", "Uber Eats", "Takeaways", 18.0),
            ("DELIVEROO", "Deliveroo", "Takeaways", 20.0),
            ("WEST MIDLANDS RAILWAY", "West Midlands Railway", "Transport", 8.0),
            ("TFL TRAVEL", "TfL", "Transport", 7.0),
            ("SPOTIFY", "Spotify", "Subscriptions", 11.99),
            ("NETFLIX.COM", "Netflix", "Subscriptions", 12.99),
            ("AMZNMKTPLACE", "Amazon", "Shopping", 35.0),
            ("PAYPAL *JDSPORTS", "JD Sports", "Shopping", 55.0),
            ("STUDENT UNION SHOP", "Student Union", "Entertainment", 12.0),
            ("GYM MEMBERSHIP", "Gym", "Health & Fitness", 30.0),
            ("PEARSON TEXTBOOK", "Textbook", "Education", 48.0),
            ("CAMPUS PRINTING", "Printing", "Education", 6.0),
            ("PAYPAL *UNKNOWN MERCHANT", "paypal unknown", "Shopping", 42.0),
            ("AMZN MARKETPLACE", "Amazon", "Shopping", 29.0),
            ("CO-OP 1845", "Co-op", "Groceries", 16.0),
            ("SQ *TINY CAFE", "Unknown Cafe", "Eating Out", 7.5),
            ("CARD PAYMENT CAFE 77", "Unknown Cafe", "Eating Out", 8.5),
        ]
        rows: list[Transaction] = []
        mcc_options = {
            "Groceries": ("5411", "5499", None),
            "Eating Out": ("5812", "5814", None),
            "Takeaways": ("5812", "5814", None),
            "Transport": ("4111", "4121", None),
            "Rent & Bills": ("4900", "6513", None),
            "Subscriptions": ("4899", "5816", None),
            "Shopping": ("5941", "5999", "5311", None),
            "Entertainment": ("7999", "7922", None),
            "Education": ("5942", "8299", None),
            "Health & Fitness": ("7997", "8011", None),
        }
        trip_starts = rng.sample(
            range((end_day - start).days + 1),
            min(3, max(1, (end_day - start).days // 45)),
        )
        trip_locations = ("Manchester", "London", "Liverpool")
        for day in range((end_day - start).days + 1):
            current = datetime.combine(start + timedelta(days=day), datetime.min.time())
            count = 3 if day % 3 else 5
            if day > 120:
                count += 1
            trip_index = next(
                (index for index, trip_start in enumerate(trip_starts)
                 if trip_start <= day < trip_start + 3),
                None,
            )
            if trip_index is not None:
                location_options = (trip_locations[trip_index],) * 3 + (None,)
            else:
                location_options = (
                    "Birmingham", "Birmingham", "Birmingham", "Birmingham",
                    "Coventry", "Solihull", None,
                )
            for _ in range(count):
                merchant_raw, merchant_clean, category, typical = rng.choice(merchants)
                amount = round(max(1.0, rng.normalvariate(typical, typical * 0.25)), 2)
                location = rng.choice(location_options)
                mcc = rng.choice(mcc_options.get(category, (None,)))
                if merchant_clean in {"Amazon", "paypal unknown"}:
                    mcc = rng.choice(("5999", "4829", None))
                rows.append(Transaction(
                    id=None, timestamp=current.replace(hour=rng.choice([8, 10, 12, 14, 18, 21, 23]),
                                                         minute=rng.choice([0, 15, 30, 45]),
                                                         second=0),
                    amount=amount, merchant_raw=merchant_raw, merchant_clean=merchant_clean,
                    location=location, category="Other", true_category=category,
                    confidence_score=0.0, status="TENTATIVE", source="SYNTHETIC",
                    mcc=mcc,
                ))
        for month in range(self.months):
            rent_month_index = start.year * 12 + start.month - 1 + month
            rent_date = date(
                rent_month_index // 12,
                rent_month_index % 12 + 1,
                1,
            )
            if rent_date > end_day:
                continue
            rent_month = datetime.combine(rent_date, datetime.min.time())
            rows.append(Transaction(
                id=None, timestamp=rent_month, amount=650.0,
                merchant_raw="STUDENT RENT", merchant_clean="Rent",
                location="Birmingham", category="Other", confidence_score=0.0,
                status="TENTATIVE", explanation="", source="SYNTHETIC",
                true_category="Rent & Bills", method="RULE",
                mcc=rng.choice(mcc_options["Rent & Bills"]),
            ))
        if self.scenario == "new_merchants":
            names = {
                "Groceries": ("NORTHLINE MARKET", "Northline Market"),
                "Eating Out": ("SQ *ORBIT NOODLES", "Orbit Noodles"),
                "Takeaways": ("PAYPAL *MEAL KIT", "Meal Kit"),
                "Transport": ("RIDEHAIL CITY", "Ridehail City"),
                "Subscriptions": ("PIXEL STREAM PLUS", "Pixel Stream Plus"),
                "Shopping": ("PAYPAL *CEDAR SUPPLY", "Cedar Supply"),
                "Entertainment": ("SQ *MOSAIC HALL", "Mosaic Hall"),
                "Health & Fitness": ("PAYPAL *MOTION STUDIO", "Motion Studio"),
                "Education": ("SQ *MOSAIC WORKSHOP", "Mosaic Workshop"),
                "Rent & Bills": ("PAYPAL *MEADOW WORKSPACE", "Meadow Workspace"),
            }
            for index, item in enumerate(rows, start=1):
                raw, clean = names[item.true_category]
                suffix = f" {index:03d}"
                item.merchant_raw = raw + suffix
                item.merchant_clean = clean + suffix
        elif self.scenario == "holiday_trip":
            locations = ("Manchester", "London", "Liverpool")
            for index, item in enumerate(rows):
                item.location = locations[index % len(locations)]
        elif self.scenario != "normal_week":
            raise ValueError(f"Unknown synthetic scenario: {self.scenario}")
        return sorted(rows, key=lambda item: item.timestamp)
