from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+asyncpg://efterklok:efterklok@localhost:5432/efterklok"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-helium"
    gemini_fallback_model: str = "gemini-4-hydrogen"

    nightscout_url: str = ""
    nightscout_token: str = ""
    nightscout_api_secret: str = ""

    app_pin: str = "1234"
    app_secret_key: str = "dev-secret-change-in-production"
    cookie_secure: bool = False
    health_webhook_key: str = ""
    login_rate_limit_max_attempts: int = 5
    login_rate_limit_window_sec: int = 300
    max_upload_image_mb: int = 15

    # Personalization & safety defaults (safe defaults for public deployments)
    app_locale: str = "en"
    enable_dose_estimates: bool = False
    max_rescue_carbs_in_range_g: int = 0
    scale_reference_text: str = "Optional ~16 cm insulin pen placed next to the plate"
    custom_ai_instructions: str = ""

    target_bg_low: float = 4.0
    target_bg_high: float = 10.0
    image_storage_dir: Path = Path("./data/images")
    timezone: str = "Europe/Stockholm"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def default_locale(self) -> str:
        raw = (self.app_locale or "en").strip().lower()
        return "sv" if raw.startswith("sv") else "en"

    def insecure_default_warnings(self) -> list[str]:
        warnings: list[str] = []
        if self.app_pin.strip() == "1234":
            warnings.append("APP_PIN is still set to the default '1234' — change it in .env before exposing the app.")
        if (
            self.app_secret_key.strip() == "dev-secret-change-in-production"
            or len(self.app_secret_key.strip()) < 32
        ):
            warnings.append(
                "APP_SECRET_KEY is using an insecure default or is shorter than 32 characters — generate a strong random secret in .env."
            )
        return warnings


@lru_cache
def get_settings() -> Settings:
    return Settings()
