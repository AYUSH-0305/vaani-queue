"""Settings, read from the environment once per process."""

from functools import lru_cache
from pathlib import Path
from typing import Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    database_url: str = "postgresql+psycopg://vaani:vaani@127.0.0.1:15432/vaani"
    redis_url: str = "redis://127.0.0.1:16379/0"
    audio_dir: Path = Path("data/audio")
    max_upload_mb: int = Field(default=512, gt=0)
    console_dir: Path | None = None

    # The one switch between mock and real. 0 means no request can reach Sarvam.
    max_real_audio_minutes: float = Field(default=0, ge=0)
    sarvam_api_key: SecretStr = SecretStr("")
    sarvam_base_url: str = "https://api.sarvam.ai"
    mock_base_url: str = "http://127.0.0.1:19000"
    sarvam_model: str = "saaras:v4"

    # Empty means "send no callback and rely on polling".
    webhook_url: str = ""
    webhook_token: SecretStr = SecretStr("")

    # Documented limits; sources in docs/sarvam-api-notes.md.
    rest_max_seconds: float = 29.5
    batch_max_seconds: float = 7200
    rest_requests_per_minute: int = Field(default=150, gt=0)
    batch_requests_per_minute: int = Field(default=20, gt=0)

    max_attempts: int = Field(default=6, gt=0)
    max_remote_restarts: int = Field(default=3, ge=0)
    backoff_base_seconds: float = 1.0
    backoff_max_seconds: float = 60.0
    http_timeout_seconds: float = 60.0
    lease_seconds: float = 30.0
    poll_first_seconds: float = 10.0
    poll_max_seconds: float = 30.0
    processing_deadline_seconds: float = 3600.0
    sweep_seconds: float = 1.0
    redispatch_seconds: float = 30.0

    worker_metrics_port: int = 0
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if self.real_mode and not self.sarvam_api_key.get_secret_value():
            raise ValueError("MAX_REAL_AUDIO_MINUTES is above 0 but SARVAM_API_KEY is empty")
        if self.webhook_url and not self.webhook_token.get_secret_value():
            raise ValueError("WEBHOOK_URL is set but WEBHOOK_TOKEN is empty")
        return self

    @property
    def real_mode(self) -> bool:
        return self.max_real_audio_minutes > 0

    @property
    def base_url(self) -> str:
        return self.sarvam_base_url if self.real_mode else self.mock_base_url

    @property
    def api_key(self) -> str:
        # The real key is never sent to the mock.
        return self.sarvam_api_key.get_secret_value() if self.real_mode else "mock-key"


@lru_cache
def get_settings() -> Settings:
    return Settings()
