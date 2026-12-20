"""Merchant-grouped simulated notification inbox."""

from collections import Counter, defaultdict
from datetime import timedelta
import pandas as pd
import streamlit as st

from expense_ai.ai.categorisers.recurrence import RecurrenceDetector
from expense_ai.models.categories import DEFAULT_CATEGORIES
from expense_ai.ui.cache import invalidate_data_cache
from expense_ai.ui.components import (
    SAFE_CALL_FAILED,
    confidence_meter,
    format_date,
    format_gbp,
    method_chip,
    page_header,
    safe_call,
)
from expense_ai.ui.flash import flash
from expense_config.settings import (
    INBOX_HISTORY_LIMIT,
    INBOX_LOCATION_CHOICES,
    INBOX_MAX_SUGGESTIONS,
    INBOX_PAGE_SIZE,
    INBOX_SNOOZE_HOURS,
    INBOX_UNDO_SECONDS,
    MAX_CATEGORY_LENGTH,
    MAX_LOCATION_LENGTH,
    SIMULATION_RECENT_DAYS,
    SIMULATION_SEED_MODULUS,
)


CATEGORIES = list(DEFAULT_CATEGORIES)


def render(service: object) -> None:
    """Render five merchant cards per page and a compact learning summary."""
    page_header(
        "Inbox",
        "Your answers teach Expense AI how to recognise your spending.",
        ":material/inbox:",
    )
    questions = safe_call(
        "Loading inbox questions", service.get_pending_questions
    ) or []
    queued_count = safe_call(
        "Loading queued questions", service.get_queued_question_count
    ) or 0
    answered_today = safe_call(
        "Loading today's answer count", service.clarification.daily_answered_count
    ) or 0
    counts = st.columns(2)
    counts[0].metric("Need your answer", len(questions))
    counts[1].metric("Queued", queued_count)
    st.progress(
        min(1.0, answered_today / service.clarification.max_questions_per_day),
        text=(
            f"{answered_today} of {service.clarification.max_questions_per_day} "
            "answers completed today"
        ),
    )
    _render_recent_undo(service)

    if queued_count and st.button(
        f"Release next batch · {queued_count} queued",
        help="Show the next group without changing the saved daily question cap.",
    ):
        with st.spinner("Releasing queued questions…"):
            released = safe_call(
                "Releasing queued questions", service.release_next_question_batch
            )
        if released is not SAFE_CALL_FAILED:
            invalidate_data_cache()
            flash(f"Released {released} questions.")
            st.rerun()

    if not questions:
        with st.container(border=True):
            st.markdown("### ✓ All caught up")
            st.write(
                "There are no questions waiting for you. Your answers help the app get smarter."
            )
            if st.button("Simulate new transactions", type="primary"):
                with st.spinner("Generating synthetic transactions…"):
                    result = safe_call(
                        "Simulating transactions", _simulate_transactions, service
                    )
                if result is not SAFE_CALL_FAILED and result:
                    flash(f"Added {len(result)} synthetic transactions.")
                    st.rerun()
        with st.expander("How Expense AI is learning"):
            _learning_summary(service)
        return

    transactions = safe_call("Loading transactions", service.get_transactions) or []
    by_id = {transaction.id: transaction for transaction in transactions}
    by_merchant: dict[str, list[dict[str, object]]] = defaultdict(list)
    for question in questions:
        transaction = by_id.get(question["transaction_id"])
        if transaction:
            by_merchant[transaction.merchant_clean].append(question)
    merchants = sorted(by_merchant)
    pages = max(1, (len(merchants) + INBOX_PAGE_SIZE - 1) // INBOX_PAGE_SIZE)
    page = min(max(0, int(st.session_state.get("inbox_page", 0))), pages - 1)
    st.session_state.inbox_page = page
    if pages > 1:
        previous, page_label, following = st.columns([1, 2, 1])
        if previous.button("Previous", disabled=page == 0):
            st.session_state.inbox_page = page - 1
            st.rerun()
        page_label.caption(f"Page {page + 1} of {pages}")
        if following.button("Next", disabled=page >= pages - 1):
            st.session_state.inbox_page = page + 1
            st.rerun()

    recurrence_detector = RecurrenceDetector(service.repository.engine)
    visible_merchants = merchants[
        page * INBOX_PAGE_SIZE:(page + 1) * INBOX_PAGE_SIZE
    ]
    for merchant in visible_merchants:
        merchant_questions = by_merchant[merchant]
        merchant_transactions = [
            item for item in transactions if item.merchant_clean == merchant
        ]
        safe_call(
            f"Rendering {merchant} inbox card",
            _render_merchant,
            service,
            merchant,
            merchant_questions,
            merchant_transactions,
            recurrence_detector,
            transactions,
        )
    with st.expander("How Expense AI is learning"):
        _learning_summary(service)


def _render_merchant(
    service: object,
    merchant: str,
    questions: list[dict[str, object]],
    merchant_transactions: list[object],
    recurrence_detector: RecurrenceDetector,
    all_transactions: list[object],
) -> None:
    """Render transaction context and answer controls for one merchant."""
    pending_ids = {question["transaction_id"] for question in questions}
    pending_transactions = [
        item for item in merchant_transactions if item.id in pending_ids
    ]
    if not pending_transactions:
        return
    representative = pending_transactions[0]
    with st.container(border=True):
        st.subheader(representative.merchant_raw)
        st.caption(f"Cleaned merchant: {merchant}")
        method_chip(representative.method or "OTHER")
        confidence_meter(float(representative.confidence_score or 0))
        st.caption(_why_this_question(representative))
        st.dataframe(
            pd.DataFrame([
                {
                    "Date": format_date(item.timestamp),
                    "Amount": format_gbp(item.amount),
                    "Location": item.location or "Unknown",
                }
                for item in sorted(
                    pending_transactions, key=lambda item: item.timestamp
                )
            ]),
            hide_index=True,
            use_container_width=True,
        )
        previous = sorted(
            (item for item in merchant_transactions if item.id not in pending_ids),
            key=lambda item: item.timestamp,
        )
        if previous:
            st.caption("Previous spend at this merchant")
            st.bar_chart(pd.DataFrame({
                "Date": [
                    item.timestamp for item in previous[-INBOX_HISTORY_LIMIT:]
                ],
                "Amount": [
                    item.amount for item in previous[-INBOX_HISTORY_LIMIT:]
                ],
            }).set_index("Date"))
            average = sum(item.amount for item in previous) / len(previous)
            st.caption(f"Average previous payment: {format_gbp(average)}")

        recurrence = recurrence_detector.detect(
            representative, merchant_transactions
        )
        if recurrence.count >= 3:
            interval = recurrence.interval or "irregular"
            st.info(
                f"Possible recurring payment: {recurrence.count} payments, "
                f"about {interval}. Review the pattern before marking it recurring."
            )
        question_types: dict[str, list[dict[str, object]]] = defaultdict(list)
        for question in questions:
            question_types[str(question["question_type"])].append(question)
        locations = Counter(
            item.location for item in previous if item.location
        )
        for question_type, grouped in question_types.items():
            question = grouped[0]
            question_id = int(question["id"])
            st.markdown(f"**{question['prompt_text']}**")
            if question_type == "CATEGORY":
                _category_controls(
                    service, question_id, grouped, all_transactions
                )
            elif question_type == "LOCATION":
                _location_controls(service, question_id, locations)
            else:
                _option_controls(service, question_id, grouped)
            action_columns = st.columns(2)
            if action_columns[0].button(
                f"Skip for {INBOX_SNOOZE_HOURS} hours",
                key=f"q-{question_id}-snooze",
                help="Hide this question until tomorrow; it will return to the inbox.",
            ):
                with st.spinner("Snoozing this question…"):
                    result = safe_call(
                        "Snoozing the question",
                        service.snooze_question,
                        question_id,
                    )
                if result:
                    invalidate_data_cache()
                    flash(
                        f"Question snoozed for {INBOX_SNOOZE_HOURS} hours.",
                        "info",
                    )
                    st.rerun()
            if action_columns[1].button(
                "Not sure",
                key=f"q-{question_id}-not-sure",
                help="Leave the question open rather than guessing.",
            ):
                recorded = safe_call(
                    "Recording your response", service.mark_question_unsure,
                    question_id,
                )
                if recorded:
                    invalidate_data_cache()
                    flash(
                        "We'll leave this question open and show it after higher-priority questions.",
                        "info",
                    )
                    st.rerun()
            with st.expander("Why am I being asked?"):
                st.write(representative.explanation or question["prompt_text"])
                alternatives = [
                    item for item in str(question["options"] or "").split("|")
                    if item and item != representative.category
                ]
                if alternatives:
                    st.caption("Other possible categories: " + ", ".join(alternatives))


def _why_this_question(transaction: object) -> str:
    """Explain uncertainty without claiming unsupported confidence provenance."""
    confidence = float(transaction.confidence_score or 0)
    category = transaction.category or "this category"
    return (
        f"I'm {confidence:.0%} sure this is {category}. "
        "I ask when the evidence is not strong enough to decide automatically."
    )


def _category_controls(
    service: object,
    question_id: int,
    questions: list[dict[str, object]],
    transactions: list[object],
) -> None:
    """Offer quick categories and a keyboard-submittable category form."""
    suggestions = list(dict.fromkeys(
        option for question in questions
        for option in str(question["options"] or "").split("|") if option
    ))[:INBOX_MAX_SUGGESTIONS]
    for category in suggestions:
        if st.button(
            category,
            key=f"q-{question_id}-suggestion-{category}",
            help="Use this category and teach the app about this merchant.",
        ):
            _answer(service, question_id, category, undoable=True)
    categories = list(dict.fromkeys(
        CATEGORIES + [item.category for item in transactions if item.category]
        + suggestions
    ))
    with st.form(f"category-answer-{question_id}"):
        selected = st.selectbox(
            "Choose a category",
            categories,
            key=f"q-{question_id}-category-select",
            help="Select a category or type a new one below.",
        )
        custom = st.text_input(
            "Create a new category",
            max_chars=MAX_CATEGORY_LENGTH,
            placeholder="For example, Society membership",
            key=f"q-{question_id}-custom-category",
        )
        submitted = st.form_submit_button("Apply category", type="primary")
    if submitted:
        _answer(
            service, question_id, custom.strip() or selected, undoable=True
        )


def _location_controls(
    service: object,
    question_id: int,
    locations: Counter[str],
) -> None:
    """Show usual locations and an explicit, bounded location input."""
    for location, _ in locations.most_common(INBOX_LOCATION_CHOICES):
        if st.button(location, key=f"q-{question_id}-location-{location}"):
            _answer(service, question_id, location)
    with st.form(f"location-answer-{question_id}"):
        location = st.text_input(
            "Location",
            max_chars=MAX_LOCATION_LENGTH,
            placeholder="Enter a town or city",
            key=f"q-{question_id}-location-input",
        )
        submitted = st.form_submit_button("Save location")
    if submitted and location.strip():
        _answer(service, question_id, location.strip())


def _option_controls(
    service: object,
    question_id: int,
    questions: list[dict[str, object]],
) -> None:
    """Render stored response options for a non-category question."""
    options = list(dict.fromkeys(
        option for question in questions
        for option in str(question["options"] or "").split("|") if option
    ))
    for option in options:
        if st.button(option, key=f"q-{question_id}-option-{option}"):
            _answer(service, question_id, option)


def _answer(
    service: object,
    question_id: int,
    answer: str,
    undoable: bool = False,
) -> None:
    """Save a non-stale answer and expose a short-lived undo action."""
    with st.spinner("Saving your answer…"):
        result = safe_call(
            "Saving your answer", service.answer_question, question_id, answer
        )
    if result is SAFE_CALL_FAILED:
        return
    if result is None:
        st.info("This question is no longer available.")
        return
    invalidate_data_cache()
    flash(result)
    if undoable:
        st.session_state["inbox_undo"] = {
            "expires": service.clock().timestamp() + INBOX_UNDO_SECONDS,
            "message": result,
        }
    st.rerun()


def _render_recent_undo(service: object) -> None:
    """Offer one recent category undo for the configured short interval."""
    undo = st.session_state.get("inbox_undo")
    if not undo or service.clock().timestamp() > undo["expires"]:
        st.session_state.pop("inbox_undo", None)
        return
    st.info(undo["message"])
    if st.button("Undo answer", key="inbox-undo-recent"):
        with st.spinner("Undoing your answer…"):
            undone = safe_call(
                "Undoing your answer", service.undo_category_change
            )
        if undone:
            invalidate_data_cache()
            st.session_state.pop("inbox_undo", None)
            flash("Your last category answer was undone.", "info")
            st.rerun()


def _learning_summary(service: object) -> None:
    """Show simple feedback and automatic-categorisation progress."""
    summary = safe_call(
        "Loading learning progress", service.get_learning_summary
    )
    if summary is SAFE_CALL_FAILED:
        return
    columns = st.columns(4)
    columns[0].metric("Rules learned", summary["learned_rules"])
    columns[1].metric("Answers given", summary["answers"])
    columns[2].metric("Auto-categorised", f"{summary['auto_percent']:.0%}")
    columns[3].metric(
        "Model retrained",
        str(summary["last_trained_at"] or "Not yet"),
    )
    st.progress(float(summary["auto_percent"]))


def _simulate_transactions(service: object) -> list[object]:
    """Load recent, unique synthetic rows for the caught-up state."""
    from expense_ai.sources.synthetic import SyntheticBankSource
    from expense_ai.sources.synthetic import select_recent_unique_transactions

    now = service.clock()
    seed = int(now.timestamp()) % SIMULATION_SEED_MODULUS
    transactions = list(
        SyntheticBankSource(
            seed=seed,
            months=1,
            end_date=now,
            scenario="normal_week",
        ).fetch_transactions()
    )
    earliest = now - timedelta(days=SIMULATION_RECENT_DAYS)
    candidates = [item for item in transactions if item.timestamp >= earliest]
    batch = select_recent_unique_transactions(
        candidates,
        service.get_transactions(),
        INBOX_PAGE_SIZE,
        now,
        seed,
    )
    if len(batch) < INBOX_PAGE_SIZE:
        st.warning(
            "There are not enough unique recent transactions to simulate a new batch."
        )
        return []
    ingested = service.ingest_all(batch)
    invalidate_data_cache()
    return ingested
