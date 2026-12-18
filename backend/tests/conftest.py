import pytest

from app import gemini_client
from app.security import public_rate_limiter


@pytest.fixture(autouse=True)
def _fast_and_isolated(monkeypatch):
    """No real backoff waits and a fresh rate limiter for every test."""

    monkeypatch.setattr(gemini_client, "_sleep", lambda seconds: None)
    public_rate_limiter.reset()
    yield
    public_rate_limiter.reset()
