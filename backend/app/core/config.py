from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    frontend_origin: str = "http://localhost:3000"
    llm_provider: str = "demo"
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    tavily_api_key: str = ""
    database_url: str = ""
    redis_url: str = ""
    upload_dir: str = "./storage/uploads"
    max_upload_mb: int = 25

    # Phase 6: Clerk authentication / 3-tier organization RBAC.
    # DEV_BYPASS_AUTH=true defaults to org_dev_default / org:admin for local
    # development and the offline test suite. Set false in production to
    # require verified Clerk session JWTs.
    dev_bypass_auth: bool = True
    clerk_jwks_url: str = ""
    clerk_issuer: str = ""
    clerk_audience: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
