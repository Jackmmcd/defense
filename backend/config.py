"""Application configuration (environment variables / .env)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Bump when deterministic segmentation/extraction logic changes. Records carry
# the version that produced them so results can be reproduced and re-run.
PARSER_VERSION = "1.3.1"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://dpi@localhost:5433/defense_procurement"
    test_database_url: str = "postgresql+psycopg://dpi@localhost:5433/defense_procurement_test"

    # USPTO Open Data Portal key (free; data.uspto.gov) for weekly patent bulk files. Keep it in .env only.
    uspto_api_key: str = ""

    source_base_url: str = "https://www.war.gov"
    archive_url_template: str = "https://www.war.gov/News/Contracts/?Page={page}"
    archive_start_page: int = 250
    archive_end_page: int = 300

    # live = request the origin directly; wayback = Internet Archive captures of the same URLs
    source_mode: str = "live"
    wayback_base: str = "https://web.archive.org/web"
    # Snapshot closest to this timestamp (YYYY[MMDD[hhmmss]]) is used.
    wayback_timestamp: str = "2026"

    crawler_user_agent: str = (
        "DefenseProcurementResearch/0.1 (public-data research crawler; respects robots.txt)"
    )
    request_min_interval_seconds: float = 1.0
    request_timeout_seconds: float = 30.0
    # Overall limit for one response (per-read timeouts do not catch slow trickles).
    request_total_timeout_seconds: float = 120.0
    max_retries: int = 4
    backoff_base_seconds: float = 2.0
    max_consecutive_blocks: int = 2
    respect_robots_txt: bool = True

    storage_dir: Path = PROJECT_ROOT / "storage"

    ai_provider: str = "none"
    anthropic_api_key: str = ""
    ai_model: str = "claude-opus-5-5"
    ai_confidence_threshold: float = 0.6
    ai_max_calls_per_run: int = 50

    # Federal award data (USAspending.gov, which republishes FPDS). Public; no API key.
    usaspending_api_base: str = "https://api.usaspending.gov/api/v2"
    # DoD may report to FPDS up to 90 days after award, so unmatched contracts are retried
    # once their last attempt is older than this; matched ones are refreshed after the second value.
    enrich_retry_not_found_days: int = 14
    enrich_refresh_matched_days: int = 90
    # Upper bound on reported modifications stored per contract (100 per request).
    enrich_max_transactions: int = 500

    api_cors_origins: str ="http://localhost:5173,http://127.0.0.1:5173"

    @property
    def storage_path(self) -> Path:
        p = Path(self.storage_dir)
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def html_dir(self) -> Path:
        return self.storage_path / "html"

    @property
    def export_dir(self) -> Path:
        return self.storage_path / "exports"


@lru_cache
def get_settings() -> Settings:
    return Settings()


CONFIG_DIR = PROJECT_ROOT / "config"
