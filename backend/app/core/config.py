"""Environment-driven application settings."""

from datetime import timedelta, timezone, tzinfo
from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOCAL_ORIGINS = "http://localhost:3000,http://localhost:5173"


class Settings(BaseSettings):
    # Keeps credentials out of configuration error messages.
    model_config = SettingsConfigDict(hide_input_in_errors=True)

    database_url: SecretStr | None = None
    # Used when the URL has no `sslmode`. Unset: `require` for a remote
    # database in production, otherwise the PostgreSQL default.
    database_sslmode: (
        Literal["disable", "require", "verify-ca", "verify-full"] | None
    ) = None

    # Defaults to the locked-down mode if APP_ENV is not set.
    app_env: Literal["development", "production"] = "production"

    # Comma-separated. Unset means localhost in development, none in production.
    cors_allowed_origins: str | None = None

    max_body_bytes: int = Field(default=65_536, ge=1024)
    # Per minute, per process.
    rate_limit_auth_failures: int = Field(default=10, ge=1)
    rate_limit_requests: int = Field(default=120, ge=1)
    rate_limit_confirmations: int = Field(default=20, ge=1)

    hotel_timezone: str = "Asia/Kolkata"
    max_stay_nights: int = Field(default=30, ge=1, le=365)
    max_advance_days: int = Field(default=365, ge=0, le=1095)

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def cors_origins(self) -> list[str]:
        raw = self.cors_allowed_origins
        if raw is None:
            raw = "" if self.is_production else LOCAL_ORIGINS
        return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]

    @property
    def hotel_tz(self) -> tzinfo:
        try:
            return ZoneInfo(self.hotel_timezone)
        except ZoneInfoNotFoundError:
            # Windows has no system time zone database. India has no daylight
            # saving, so a fixed offset is exact for the hotel's current zone.
            if self.hotel_timezone == "Asia/Kolkata":
                return timezone(timedelta(hours=5, minutes=30), "IST")
            raise

    @model_validator(mode="after")
    def check_configuration(self) -> "Settings":
        if self.is_production and "*" in self.cors_origins:
            raise ValueError("Wildcard CORS origins are not allowed in production.")
        try:
            self.hotel_tz
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("HOTEL_TIMEZONE is not a known time zone.") from error
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
