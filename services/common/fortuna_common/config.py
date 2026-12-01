from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://fortuna:fortuna@postgres:5432/fortuna"
    # La SEC exige un User-Agent identifiant l'appelant : "Nom contact@domaine"
    sec_user_agent: str = "Fortuna research admin@example.com"
    http_timeout: float = 30.0
    log_level: str = "INFO"
    jwt_secret: str = "change-me"
    jwt_ttl_hours: int = 24 * 7


@lru_cache
def get_settings() -> Settings:
    return Settings()
