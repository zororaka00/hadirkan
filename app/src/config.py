from functools import lru_cache
from pathlib import Path
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env",
        extra="ignore",
        hide_input_in_errors=True,
    )
    database_url: str
    public_origin: str = "http://localhost:8080"
    setup_token: str = Field(default="", repr=False)
    jwt_secret: str = Field(min_length=32)
    app_encryption_key: str
    employee_session_days: int = Field(default=90, gt=0)
    admin_session_days: int = Field(default=7, gt=0)
    storage_driver: Literal["local", "s3"] = "local"
    local_storage_dir: Path = Path("storage/selfies")
    s3_endpoint_url: str = ""
    s3_region: str = "auto"
    s3_bucket: str = ""
    s3_key_prefix: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_addressing_style: Literal["auto", "path", "virtual"] = "auto"
    s3_serve_mode: Literal["presigned", "proxy"] = "presigned"
    s3_presigned_expires_sec: int = Field(default=300, ge=1, le=3600)

    @model_validator(mode="after")
    def validate(self):
        Fernet(self.app_encryption_key)
        if self.storage_driver == "s3" and not self.s3_bucket:
            raise ValueError("S3_BUCKET is required")
        return self


@lru_cache
def settings():
    return Settings()
