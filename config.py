import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

BASE_DIR = Path(__file__).resolve().parent


class Settings(BaseModel):
    """Pinecone, embedding, chunking and retrieval settings."""

    # Pinecone
    index_name: str = Field(min_length=1)
    namespace: str = Field(default="corvus-docs", min_length=1)
    cloud: str = "aws"
    region: str = "us-east-1"
    metric: Literal["cosine", "dotproduct", "euclidean"] = "cosine"
    upsert_batch_size: int = Field(default=100, gt=0)
    # Embeddings
    embedding_model: str = "text-embedding-3-small"
    embedding_dimension: int = Field(default=1536, gt=0)
    # Chunking (tokens)
    chunk_size: int = Field(default=600, gt=0)
    chunk_overlap: int = Field(default=80, ge=0)
    token_encoding: str = "cl100k_base"
    # Retrieval
    top_k: int = Field(default=5, gt=0)
    vector_weight: float = Field(default=0.5, ge=0)
    bm25_weight: float = Field(default=0.5, ge=0)
    # Paths
    data_dir: Path = BASE_DIR / "data"
    golden_set_path: Path = BASE_DIR / "golden_set.json"

    @model_validator(mode="after")
    def _check_weights(self) -> "Settings":
        if self.vector_weight <= 0 and self.bm25_weight <= 0:
            raise ValueError("At least one of vector_weight and bm25_weight must be greater than 0")
        return self


def env(name: str) -> str | None:
    """Return the stripped environment variable, or None when missing or empty."""
    value = (os.getenv(name) or "").strip()
    return value or None


def require_env(name: str) -> str:
    """Return the environment variable or fail with a clear message before calling the provider."""
    value = env(name)
    if value is None:
        raise ValueError(f"{name} is not set in the environment or .env file.")
    return value


def _present(values: dict[str, Any]) -> dict[str, Any]:
    # Unset variables are dropped so the model defaults apply.
    return {key: value for key, value in values.items() if value is not None}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        index_name=require_env("INDEX_NAME"),
        **_present(
            {
                "namespace": env("PINECONE_NAMESPACE"),
                "embedding_model": env("EMBEDDING_MODEL"),
                "embedding_dimension": env("EMBEDDING_DIMENSION"),
            }
        ),
    )


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Silence SDK HTTP logs so only the pipeline logs are shown.
    for noisy in ("httpx", "httpx2", "httpcore", "pinecone", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
