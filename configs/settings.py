from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    project_root: Path = Path(__file__).resolve().parent.parent
    data_dir: Path = project_root / "data"
    raw_data_dir: Path = data_dir / "raw"
    configs_dir: Path = project_root / "configs"

    database_url: str = f"sqlite:///{project_root / 'data' / 'scouting.db'}"
    default_season: str = "2026-2027"
    min_minutes_threshold: int = 450  # Minimum minutes before is_low_sample = True
    attribute_boost_factor: float = 0.25  # Weight multiplier boost for preferred attributes

    # Gemini API (Phase 2)
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_models: list[str] = [
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-2.5-flash-lite",
    ]

    # External APIs (Phase 4)
    transfermarkt_api_url: str = "https://transfermarkt-api.fly.dev"


settings = Settings()