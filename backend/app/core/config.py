from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False, extra="ignore")

    app_name: str = "Oriental Medicine Knowledge Base"
    app_env: str = "development"
    secret_key: SecretStr = SecretStr("development-only-change-me-32-chars")
    database_url: str = "sqlite+aiosqlite:///./oriental.sqlite3"
    redis_url: str = "redis://localhost:6379/0"
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "medical_knowledge_v1"
    storage_root: Path = Path("../storage")
    allowed_origins: list[str] = ["http://localhost:5173"]
    max_upload_mb: int = Field(default=512, ge=1, le=4096)
    max_pdf_pages: int = Field(default=3000, ge=1)
    min_free_disk_mb: int = Field(default=2048, ge=256)
    ocr_high_confidence: float = Field(default=0.98, ge=0, le=1)
    ocr_medium_confidence: float = Field(default=0.95, ge=0, le=1)
    ocr_low_confidence: float = Field(default=0.85, ge=0, le=1)
    ocr_dpi: int = Field(default=300, ge=150, le=600)
    ocr_profile: str = "automatic"
    ocr_max_attempts_per_region: int = Field(default=3, ge=1, le=5)
    ocr_enable_tesseract_fallback: bool = True
    embedding_model: str = "BAAI/bge-m3"
    embedding_dimension: int = 1024
    embedding_batch_size: int = 2
    bootstrap_admin_email: str = "admin@example.local"
    bootstrap_admin_password: SecretStr = SecretStr("change-this-password")
    access_token_minutes: int = 30
    refresh_token_days: int = Field(default=7, ge=1, le=90)
    max_terminology_import_mb: int = Field(default=5, ge=1, le=50)

    @field_validator("storage_root")
    @classmethod
    def normalize_storage_root(cls, value: Path) -> Path:
        return value.expanduser().resolve()


@lru_cache
def get_settings() -> Settings:
    return Settings()
