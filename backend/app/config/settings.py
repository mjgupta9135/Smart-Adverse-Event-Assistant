from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "Smart Adverse Event Platform"
    VERSION: str = "1.0.0"
    API_PREFIX: str = "/api/v1"

    GCP_PROJECT_ID: str = "gcp-ai-st"
    GCP_REGION: str = "us-central1"
    GCS_BUCKET_NAME: str = "smart-adverse-event-gcp-ai-st"

    GEMINI_MODEL: str = "gemini-3-flash-preview"
    GEMINI_LOCATION: str = "global"

    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"
    CORS_ORIGINS: str = "http://localhost:5173"

    @property
    def cors_origins_list(self) -> List[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()