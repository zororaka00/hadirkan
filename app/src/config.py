import logging
from functools import lru_cache
from ipaddress import ip_address, ip_network
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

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
    selfie_retention_days: int = Field(default=0, ge=0, le=36500)
    trusted_proxies: str = ""
    setup_token: str = Field(default="", repr=False)
    jwt_secret: str = Field(min_length=32)
    app_encryption_key: str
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
        url = urlsplit(self.public_origin)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.path not in ("", "/")
            or "?" in self.public_origin
            or "#" in self.public_origin
            or any(c.isspace() for c in self.public_origin)
            or "\\" in self.public_origin
            or url.netloc.endswith(":")
            or url.port == 0
        ):
            raise ValueError("PUBLIC_ORIGIN must be an HTTP or HTTPS origin without a path")
        authority = url.netloc.lower()
        if (url.scheme, url.port) in {("https", 443), ("http", 80)}:
            authority = authority.rsplit(":", 1)[0]
        self.public_origin = f"{url.scheme}://{authority}"
        if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
            logging.getLogger(__name__).warning(
                "PUBLIC_ORIGIN needs HTTPS for secure sessions and camera access outside localhost"
            )
        try:
            ip_address(url.hostname)
        except ValueError:
            pass
        else:
            logging.getLogger(__name__).warning(
                "PUBLIC_ORIGIN uses an IP address (%s); browsers reject IP addresses for WebAuthn passkeys. Use a domain name or localhost.",
                url.hostname,
            )
        for network in self.trusted_proxies.split():
            ip_network(network)
        Fernet(self.app_encryption_key)
        if self.storage_driver == "s3" and not self.s3_bucket:
            raise ValueError("S3_BUCKET is required")
        return self


@lru_cache
def settings():
    return Settings()
