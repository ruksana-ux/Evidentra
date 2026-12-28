import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def offline_test_settings(monkeypatch):
    """Keep the test suite hermetic: never call live search, LLM, DB or Redis."""
    monkeypatch.setattr(settings, "tavily_api_key", "")
    monkeypatch.setattr(settings, "llm_provider", "demo")
    monkeypatch.setattr(settings, "database_url", "")
    monkeypatch.setattr(settings, "redis_url", "")
