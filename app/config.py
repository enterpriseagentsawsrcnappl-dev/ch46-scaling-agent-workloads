"""Runtime settings, read from environment variables (12-factor)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SCALE_", extra="ignore")

    database_url: str | None = None          # None: in-memory store (tests, local demo)
    model_provider: str = "offline"          # "offline" or "bedrock"
    bedrock_model_id: str = "anthropic.claude-3-5-haiku-20241022-v1:0"
    aws_region: str = "us-east-1"
    min_instances: int = 2                   # baseline floor (normal day)
    max_instances: int = 12                  # ceiling for the peak
    scale_step: int = 4                      # instances added per scaling tick when scaling up
    model_quota: int = 8                     # account quota: concurrent model calls
    max_wait_s: float = 2.5                  # admission budget: queue wait we accept per instance
    tick_s: int = 30                         # scaling evaluation interval (seconds)
    retry_after_s: int = 30                  # told to shed requests


@lru_cache
def get_settings() -> Settings:
    return Settings()
