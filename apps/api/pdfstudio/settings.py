"""Runtime configuration, read from PDFSTUDIO_* environment variables."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PDFSTUDIO_")

    max_upload_mb: int = 50
    max_pages: int = 500
    # Images larger than this many pixels are rejected before decoding (decompression-bomb guard).
    max_image_pixels: int = 150_000_000
    convert_timeout_s: int = 60
    sync_job_limit_s: int = 30
    max_concurrent_conversions: int = 2
    # Conversions waiting or running at once; more get 503 server_busy with Retry-After.
    max_pending_conversions: int = 20
    job_ttl_s: int = 900
    # PDFs handed to the editor (POST /documents), e.g. from the Word add-in.
    handoff_ttl_s: int = 3600
    max_handoff_documents: int = 50
    # Office files are zip containers; refuse obvious zip bombs before LibreOffice sees them.
    max_zip_entries: int = 10_000
    max_zip_uncompressed_mb: int = 1024
    soffice_path: str = "soffice"
    cors_origins: list[str] = ["http://localhost:5173"]
    font_dirs: list[Path] = [Path("/usr/share/fonts"), Path("/usr/local/share/fonts")]
    font_cache_dir: Path = Path.home() / ".cache" / "pdfstudio" / "fonts"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


settings = Settings()
