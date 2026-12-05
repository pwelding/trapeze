"""Runtime configuration, read from PDFSTUDIO_* environment variables."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PDFSTUDIO_")

    max_upload_mb: int = 50
    max_pages: int = 500
    convert_timeout_s: int = 60
    sync_job_limit_s: int = 30
    soffice_path: str = "soffice"
    cors_origins: list[str] = ["http://localhost:5173"]


settings = Settings()
