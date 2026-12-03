import os
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # extra="allow" keeps custom LLM_<NAME>_* entries from .env available via custom_provider_setting().
    model_config = SettingsConfigDict(env_file=".env", extra="allow")

    supabase_url: str = ""
    supabase_service_key: str = ""
    supabase_bucket: str = "sops"
    groq_api_key: str = ""
    gemini_api_key: str = ""
    groq_model: str = ""
    gemini_model: str = ""
    llm_primary_provider: str = "groq"
    llm_fallback_provider: str = ""
    llm_timeout_seconds: float = 60
    analysis_max_chars: int = 12000
    cors_origins: str = "http://localhost:5173"
    max_upload_mb: int = 10

    def custom_provider_setting(self, name: str, field: str) -> str:
        """Value of LLM_<NAME>_<FIELD> for a user-defined provider (from .env or the process environment)."""
        key = f"llm_{name}_{field}".lower()
        extra = self.model_extra or {}
        return str(extra.get(key) or os.environ.get(key.upper()) or "").strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()
