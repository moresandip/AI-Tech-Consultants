from functools import lru_cache
from pathlib import Path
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

    task3_port: int = 8003
    knowledge_brain_url: str = "http://localhost:8001"
    knowledge_brain_api_key: str = "local-dev-token"
    knowledge_brain_timeout: float = 12.0

    default_hourly_rate: float = 110.0
    default_currency: str = "USD"
    default_tax_rate: float = 0.0

    db_path: Path = TASK_DIR / "data" / "scope.db"
    transcripts_dir: Path = TASK_DIR / "transcripts"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.db_path.parent.mkdir(parents=True, exist_ok=True)
    return s


MODEL_PRICING_PER_MTOK = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-haiku-4-5": (0.80, 4.00),
}


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    in_r, out_r = MODEL_PRICING_PER_MTOK.get(model, (2.00, 10.00))
    return round((input_tokens * in_r + output_tokens * out_r) / 1_000_000.0, 6)
