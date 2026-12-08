from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM Provider ("openrouter", "gemini", or "huggingface")
    llm_provider: str = "openrouter"

    # OpenRouter (default free provider)
    openrouter_api_key: str = ""
    openrouter_model_fast: str = "liquid/lfm-3-1.7b:free"
    openrouter_model_pro: str = "nvidia/nemotron-3-ultra-550b-a55b:free"

    # Google Gemini (optional)
    google_api_key: str = ""
    gemini_model_fast: str = "gemini-3.1-flash-lite-preview"
    gemini_model_pro: str = "gemini-3.1-pro-preview"

    # Hugging Face Inference (optional)
    hf_token: str = ""
    hf_model_fast: str = "Qwen/Qwen2.5-7B-Instruct"
    hf_model_pro: str = "Qwen/Qwen2.5-32B-Instruct"

    # Local Open-Source Embeddings (HuggingFace / sentence-transformers)
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dimensions: int = 384

    # Neo4j
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "fplgraphpass"
    neo4j_database: str = "neo4j"

    # Langfuse
    langfuse_enabled: bool = True
    langfuse_host: str = "http://localhost:3001"
    langfuse_public_key: str = "pk-lf-fpl-local-dev"
    langfuse_secret_key: str = "sk-lf-fpl-local-dev"

    # App & Scheduler
    admin_api_key: str = ""
    checkpoint_db_path: str = "./data/checkpoints.sqlite"
    enable_daily_sync: bool = True
    daily_sync_hour_utc: int = 4
    daily_sync_minute_utc: int = 0
    cors_origins: str = "http://localhost:3000"
    max_cypher_retries: int = 3
    cypher_result_limit: int = 50
    fpl_api_base_url: str = "https://fantasy.premierleague.com/api"
    fpl_sync_concurrency: int = 10

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
