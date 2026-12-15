import os

import pytest

# get_settings() requires INDEX_NAME; tests never reach Pinecone, so any name works.
os.environ.setdefault("INDEX_NAME", "test-index")

import ingest  # noqa: E402
from config import Settings  # noqa: E402


@pytest.fixture
def small_settings(monkeypatch):
    """Patch ingest's settings with small chunks so a short synthetic document splits into several chunks."""

    def apply(**overrides) -> Settings:
        settings = Settings(**{"index_name": "test-index", "chunk_size": 60, "chunk_overlap": 10, **overrides})
        monkeypatch.setattr(ingest, "get_settings", lambda: settings)
        return settings

    return apply
