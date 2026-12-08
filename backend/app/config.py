from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    APP_NAME: str = "Impactree ESG Sustainability Intelligence Platform"
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"

    # LLM & Embeddings
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash"
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"
    GEMINI_EMBEDDING_DIM: int = 768

    # Optional Web Search API
    TAVILY_API_KEY: str = ""

    # Database
    DATABASE_URL: str = "postgresql+psycopg://esg_user:esg_password@localhost:5432/esg_platform"

    # Storage & Scraping Guardrails
    UPLOAD_DIR: str = str(Path(__file__).resolve().parents[2] / "uploads")
    MAX_SCRAPE_RATE_PER_DOMAIN_SEC: float = 1.5
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:8000"

    model_config = SettingsConfigDict(
        env_file=[
            str(Path(__file__).resolve().parents[2] / ".env"),
            str(Path.home() / ".env"),
        ],
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
