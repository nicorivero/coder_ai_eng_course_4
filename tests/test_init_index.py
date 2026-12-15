from types import SimpleNamespace

import pytest

import init_index
import vectorstore
from init_index import ensure_index


class FakeClient:
    """Stands in for the Pinecone client: one optional existing index and a record of created ones."""

    def __init__(self, existing=None):
        self.existing = existing
        self.created = []

    def has_index(self, name):
        return self.existing is not None

    def describe_index(self, name):
        return self.existing

    def create_index(self, **kwargs):
        self.created.append(kwargs)


@pytest.fixture
def client(use_settings, monkeypatch):
    use_settings(init_index, vectorstore, index_name="idx", embedding_model="model-a", embedding_dimension=1536)

    def make(existing=None):
        fake = FakeClient(existing)
        monkeypatch.setattr(init_index, "get_client", lambda: fake)
        return fake

    return make


def test_creates_the_index_tagged_with_the_embedding_model(client):
    fake = client()
    ensure_index()
    assert len(fake.created) == 1
    assert fake.created[0]["dimension"] == 1536
    assert fake.created[0]["tags"] == {"embedding_model": "model-a"}


@pytest.mark.parametrize("tags", [None, {"embedding_model": "model-a"}])
def test_accepts_an_existing_compatible_index(client, tags):
    fake = client(SimpleNamespace(dimension=1536, tags=tags))
    ensure_index()
    assert fake.created == []


@pytest.mark.parametrize(
    ("existing", "message"),
    [
        (SimpleNamespace(dimension=768, tags=None), "dimension 768"),
        (SimpleNamespace(dimension=1536, tags={"embedding_model": "model-b"}), "embedding model 'model-b'"),
    ],
)
def test_rejects_an_index_built_for_other_embeddings(client, existing, message):
    client(existing)
    with pytest.raises(RuntimeError, match=message):
        ensure_index()
