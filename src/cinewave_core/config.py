"""Settings, read from the environment and an optional .env file."""

from functools import lru_cache
from typing import Literal, Self

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    environment: Literal["development", "production"] = "development"

    mongodb_uri: SecretStr = SecretStr("mongodb://127.0.0.1:27017/?directConnection=true")
    mongodb_dbname: str = "cinewave"

    jwt_private_key: SecretStr | None = None
    jwt_issuer: str = "cinewave-core-api"
    jwt_audience: str = "cinewave"
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    visitor_account_days: int = 7

    proxy_secret: SecretStr | None = None
    hibp_enabled: bool = True
    rate_limits_enabled: bool = True

    hold_minutes: int = 10
    max_seats_per_booking: int = 6
    max_active_holds: int = 2
    # Everyone who tries the demo shares one account, so it needs more room.
    max_active_holds_demo: int = 20
    cancel_cutoff_hours: int = 2
    cleaning_minutes: int = 20

    payment_provider: Literal["simulated", "payhere"] = "simulated"
    payment_secret: SecretStr = SecretStr("development-only-payment-secret")
    portal_url: str = "http://localhost:3000"
    public_api_url: str = "http://localhost:8000"
    payhere_base_url: str = "https://sandbox.payhere.lk"
    payhere_merchant_id: str = ""
    payhere_merchant_secret: SecretStr = SecretStr("")
    payhere_app_id: str = ""
    payhere_app_secret: SecretStr = SecretStr("")

    owner_email: str = "owner@cinewave.example"
    owner_password: SecretStr | None = None

    @model_validator(mode="after")
    def check_required_secrets(self) -> Self:
        if self.environment == "production":
            if self.jwt_private_key is None:
                raise ValueError("JWT_PRIVATE_KEY is required in production")
            if "payment_secret" not in self.model_fields_set:
                raise ValueError("PAYMENT_SECRET is required in production")
        if self.payment_provider == "payhere" and not (
            self.payhere_merchant_id and self.payhere_merchant_secret.get_secret_value()
        ):
            raise ValueError("PAYHERE_MERCHANT_ID and PAYHERE_MERCHANT_SECRET are required")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
