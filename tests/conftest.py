import os

import pytest

# get_settings() requires INDEX_NAME; tests never reach Pinecone, so any name works.
os.environ.setdefault("INDEX_NAME", "test-index")

import ingest  # noqa: E402
from config import Settings  # noqa: E402


@pytest.fixture
def use_settings(monkeypatch):
    """Patch get_settings in the given modules (each imports it by name) with one test Settings."""

    def apply(*modules, **overrides) -> Settings:
        settings = Settings(**{"index_name": "test-index", **overrides})
        for module in modules:
            monkeypatch.setattr(module, "get_settings", lambda: settings)
        return settings

    return apply


@pytest.fixture
def small_settings(use_settings):
    """Small chunks so a short synthetic document splits into several chunks."""

    def apply(**overrides) -> Settings:
        return use_settings(ingest, **{"chunk_size": 60, "chunk_overlap": 10, **overrides})

    return apply
