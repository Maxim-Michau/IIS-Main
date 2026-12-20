"""Tests for optional LLM categorisation."""

import logging
from datetime import datetime

from expense_ai.ai.categorisers.llm import LLMCategoriser
from expense_ai.models.transaction import Transaction


class MockClient:
    """Minimal mocked Anthropic client."""

    class Messages:
        """Minimal messages API."""

        @staticmethod
        def create(**kwargs):
            """Return structured mock JSON."""
            class Block:
                text = '{"category": "Groceries", "confidence": 0.90, "reason": "Food shop"}'
            class Response:
                content = [Block()]
            return Response()

    messages = Messages()


def test_llm_structured_mock() -> None:
    """Mocked LLM returns a validated prediction."""
    categoriser = LLMCategoriser(enabled=True, client=MockClient())
    prediction = categoriser.categorise(
        Transaction(None, datetime.now(), 10.0, "TESCO", "tesco", "Birmingham")
    )
    assert prediction.category == "Groceries"
    assert prediction.confidence_score == 0.90


def test_llm_extracts_fenced_json_and_retries_once(monkeypatch) -> None:
    """Fenced JSON is accepted and a single failed request is retried."""
    class RetryClient:
        def __init__(self) -> None:
            self.calls = 0
            self.models = []

        class Messages:
            def __init__(self, owner: "RetryClient") -> None:
                self.owner = owner

            def create(self, **kwargs):
                self.owner.calls += 1
                self.owner.models.append(kwargs["model"])
                if self.owner.calls == 1:
                    raise RuntimeError("temporary error")

                class Block:
                    text = (
                        'Result:\n```json\n{"category":"Travel",'
                        '"confidence":0.8,"reason":"Trip"}\n```'
                    )

                class Response:
                    content = [Block()]

                return Response()

        @property
        def messages(self):
            return self.Messages(self)

    client = RetryClient()
    monkeypatch.setenv("ANTHROPIC_MODEL", "test-model")
    categoriser = LLMCategoriser(enabled=True, client=client)
    prediction = categoriser.categorise(
        Transaction(None, datetime.now(), 10.0, "TRAIN", "Train", "London")
    )

    assert prediction.category == "Travel"
    assert client.calls == 2
    assert client.models == ["test-model", "test-model"]


def test_llm_connection_test_makes_one_small_request(monkeypatch) -> None:
    """The connection check makes one minimal request without rendering secrets."""
    class ConnectionClient:
        def __init__(self) -> None:
            self.request = None

        class Messages:
            def __init__(self, owner: "ConnectionClient") -> None:
                self.owner = owner

            def create(self, **kwargs):
                self.owner.request = kwargs

        @property
        def messages(self):
            return self.Messages(self)

    client = ConnectionClient()
    monkeypatch.setenv("ANTHROPIC_MODEL", "test-model")
    LLMCategoriser(enabled=True, client=client).test_connection()

    assert client.request["model"] == "test-model"
    assert client.request["max_tokens"] == 8


def test_llm_failure_log_does_not_expose_provider_error_or_key(caplog) -> None:
    """Provider failures log only their type and never echo credential text."""
    secret = "sk-test-secret"

    class FailingClient:
        class Messages:
            @staticmethod
            def create(**kwargs):
                raise RuntimeError(f"request failed with {secret}")

        messages = Messages()

    categoriser = LLMCategoriser(enabled=True, client=FailingClient())
    with caplog.at_level(logging.WARNING):
        prediction = categoriser.categorise(
            Transaction(None, datetime.now(), 10.0, "TRAIN", "Train", "London")
        )

    assert prediction.category == "Other"
    assert secret not in caplog.text
    assert "RuntimeError" in caplog.text
