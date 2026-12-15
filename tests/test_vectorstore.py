from types import SimpleNamespace

import vectorstore
from vectorstore import PineconeRetriever, _pinecone_metadata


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
