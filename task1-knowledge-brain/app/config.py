from pathlib import Path
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[2]
TASK_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=[str(ROOT_DIR / ".env"), str(TASK_DIR / ".env")],
        env_file_encoding="utf-8",
        extra="ignore",
    )

    anthropic_api_key: str = ""
    offline_mode: bool = False
    claude_primary_model: str = "claude-sonnet-5-5"
    claude_fast_model: str = "claude-haiku-5-5"

    task1_port: int = 8001
    knowledge_brain_api_key: str = "local-dev-token"

    bd_sitemap_url: str = "https://support.brilliantdirectories.com/support/sitemap.xml"
    crawl_delay_seconds: float = 0.5
    crawl_max_concurrency: int = 3
    crawl_max_retries: int = 3
    enable_vision_ingestion: bool = True
    daily_sync_enabled: bool = False
    daily_sync_hour: int = 2

    db_path: Path = TASK_DIR / "data" / "knowledge.db"
    images_dir: Path = TASK_DIR / "data" / "images"
    seed_file: Path = TASK_DIR / "data" / "seed_articles.json"

    chunk_max_chars: int = 600
    chunk_overlap_chars: int = 100
    top_k_retrieval: int = 6
    min_relevance_score: float = 0.36


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    settings.images_dir.mkdir(parents=True, exist_ok=True)
    return settings
