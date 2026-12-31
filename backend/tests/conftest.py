import pytest

from app.core.config import settings
from app.db.session import reset_schema_cache
from app.db.store import reset_org_store


@pytest.fixture(autouse=True)
def offline_test_settings(monkeypatch):
    """Keep the test suite hermetic: never call live search, LLM, DB or Redis."""
    monkeypatch.setattr(settings, "tavily_api_key", "")
    monkeypatch.setattr(settings, "llm_provider", "demo")
    monkeypatch.setattr(settings, "database_url", "")
    monkeypatch.setattr(settings, "redis_url", "")
    # Phase 6: default to the local dev-bypass admin identity; tests that
    # exercise real Clerk JWT verification opt out explicitly.
    monkeypatch.setattr(settings, "dev_bypass_auth", True)
    monkeypatch.setattr(settings, "clerk_jwks_url", "")
    monkeypatch.setattr(settings, "clerk_issuer", "")
    monkeypatch.setattr(settings, "clerk_audience", "")
    reset_org_store()
    reset_schema_cache()
    yield
    reset_org_store()
    reset_schema_cache()
