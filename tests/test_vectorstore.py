from types import SimpleNamespace

import pytest
from langchain_core.documents import Document

import vectorstore
from vectorstore import (
    PineconeRetriever,
    _pinecone_metadata,
    check_index_state,
    corpus_fingerprint,
    record_index_state,
    upsert_records,
)


class FakeIndex:
    """Stands in for a Pinecone index: records the query and returns fixed matches."""

    def __init__(self, matches):
        self.matches = matches
        self.calls = []

    def query(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(matches=self.matches)


def test_pinecone_retriever_builds_documents_from_metadata(monkeypatch):
    monkeypatch.setattr(vectorstore, "get_embeddings", lambda: SimpleNamespace(embed_query=lambda q: [0.1, 0.2]))
    match = SimpleNamespace(id="a.md#0", score=0.9, metadata={"text": "contenido", "source": "a.md", "page": "Intro"})
    index = FakeIndex([match])

    docs = PineconeRetriever(index=index, namespace="ns", k=3).invoke("pregunta")

    assert index.calls == [{"vector": [0.1, 0.2], "top_k": 3, "namespace": "ns", "include_metadata": True}]
    assert len(docs) == 1
    assert docs[0].id == "a.md#0"
    assert docs[0].page_content == "contenido"
    assert docs[0].metadata == {"source": "a.md", "page": "Intro", "id": "a.md#0", "score": 0.9}


def test_pinecone_metadata_drops_id_and_none_values():
    metadata = {"id": "a.md#0", "source": "a.md", "page": None, "tags": ["x"], "start_index": 0}
    assert _pinecone_metadata(metadata) == {"source": "a.md", "tags": ["x"], "start_index": 0}


@pytest.mark.parametrize(
    ("model", "expected"), [("text-embedding-3-small", 1536), ("text-embedding-ada-002", None)]
)
def test_get_embeddings_sends_dimensions_only_to_v3_models(use_settings, monkeypatch, model, expected):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    use_settings(vectorstore, embedding_model=model, embedding_dimension=1536)
    vectorstore.get_embeddings.cache_clear()
    try:
        assert vectorstore.get_embeddings().dimensions == expected
    finally:
        vectorstore.get_embeddings.cache_clear()


def test_upsert_records_raises_when_a_batch_fails(use_settings):
    use_settings(vectorstore)
    index = SimpleNamespace(upsert=lambda **kwargs: SimpleNamespace(has_errors=True, failed_items=["a.md#0"]))
    with pytest.raises(RuntimeError, match="a.md#0"):
        upsert_records(index, [{"id": "a.md#0"}], "ns")


def _chunks(*texts: str) -> list[Document]:
    return [Document(page_content=text, metadata={"id": f"a.md#{i}"}) for i, text in enumerate(texts)]


def test_corpus_fingerprint_is_stable_and_tracks_text_changes():
    assert corpus_fingerprint(_chunks("uno", "dos")) == corpus_fingerprint(_chunks("uno", "dos"))
    assert corpus_fingerprint(_chunks("uno", "dos")) != corpus_fingerprint(_chunks("uno", "tres"))


class FakeClient:
    """Stands in for the Pinecone client: holds the index tags and records tag updates."""

    def __init__(self, tags):
        self.tags = tags
        self.configured = []

    def describe_index(self, name):
        return SimpleNamespace(tags=self.tags)

    def configure_index(self, name, tags):
        self.configured.append((name, tags))


@pytest.fixture
def client(use_settings, monkeypatch):
    use_settings(vectorstore, index_name="idx", embedding_model="model-a")

    def make(tags):
        fake = FakeClient(tags)
        monkeypatch.setattr(vectorstore, "get_client", lambda: fake)
        return fake

    return make


def test_check_index_state_accepts_the_ingested_corpus(client):
    chunks = _chunks("uno", "dos")
    client({"embedding_model": "model-a", "corpus_ns": corpus_fingerprint(chunks)})
    check_index_state("ns", chunks)


@pytest.mark.parametrize(
    ("tags", "message"),
    [
        ({"embedding_model": "model-b"}, "embedding model 'model-b'"),
        ({"embedding_model": "model-a", "corpus_ns": "stale"}, "run `python ingest.py`"),
        (None, "run `python ingest.py`"),
    ],
)
def test_check_index_state_rejects_other_model_or_stale_corpus(client, tags, message):
    client(tags)
    with pytest.raises(RuntimeError, match=message):
        check_index_state("ns", _chunks("uno", "dos"))


def test_record_index_state_writes_model_and_corpus_tags(client):
    fake = client(None)
    record_index_state("ns", "abc")
    assert fake.configured == [("idx", {"embedding_model": "model-a", "corpus_ns": "abc"})]
