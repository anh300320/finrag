from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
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
    # Most tokens in one embedding batch, padding included. Chunks are batched
    # by length, so short ones go many to a batch and long ones few. 2048 was
    # fastest on CPU; on a GPU, much larger budgets pay off.
    embedding_batch_tokens: int = Field(default=2048, ge=1)

    # Chunking: no chunk's text (without its context header) is longer than
    # chunk_max_chars; prose chunks repeat the last chunk_overlap_chars of the
    # previous one. Keep chunks within the embedding model's input limit
    # (bge-small: 512 tokens, roughly 2,000 characters of English).
    chunk_max_chars: int = Field(default=2000, ge=200)
    chunk_overlap_chars: int = Field(default=200, ge=0)

    @model_validator(mode="after")
    def _overlap_below_max(self) -> "Settings":
        if self.chunk_overlap_chars >= self.chunk_max_chars // 2:
            raise ValueError("chunk_overlap_chars must be less than half of chunk_max_chars")
        return self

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
