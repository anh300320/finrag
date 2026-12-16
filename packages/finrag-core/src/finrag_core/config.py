from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Single source of truth for config, shared by both services.

    Embedding settings live here on purpose: ingestion and the RAG service
    MUST use the same model, or query vectors won't match indexed vectors.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Storage
    database_url: str = "postgresql+psycopg://finrag:finrag@localhost:5432/finrag"
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "finrag_chunks"

    # Raw documents: DATASET_ROOT/<DATASET>/<YYYY>/<MM>/<DD>/<dataset>.<YYYYMMDD>.<TICKER>.<DOC_ID>
    dataset_root: str = "./data/datasets"

    # Embeddings
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384

    # SEC EDGAR
    sec_user_agent: str = ""
    sec_max_rps: float = 8.0

    # LLM
    llm_model: str = "claude-opus-5-5"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    llm_max_tokens: int = 16000
    retrieval_top_k: int = 8


@lru_cache
def get_settings() -> Settings:
    return Settings()
