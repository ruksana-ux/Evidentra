from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_env: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    frontend_origin: str = "http://localhost:3000"
    llm_provider: str = "demo"
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"
    tavily_api_key: str = ""
    database_url: str = "postgresql://research:research_dev_password@localhost:5432/evidentra"
    redis_url: str = "redis://localhost:6379/0"
    upload_dir: str = "./storage/uploads"
    max_upload_mb: int = 25
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
