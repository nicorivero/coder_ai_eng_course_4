import pytest
from langchain_classic.retrievers import EnsembleRetriever
from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

from rag import RAGSystem, tokenize


class FakeRetriever(BaseRetriever):
    docs: list[Document]

    def _get_relevant_documents(self, query: str, *, run_manager: CallbackManagerForRetrieverRun) -> list[Document]:
        return self.docs


def _doc(chunk_id: str, text: str | None = None) -> Document:
    return Document(page_content=text or chunk_id, metadata={"id": chunk_id})


def test_tokenize_keeps_technical_terms_whole():
    assert tokenize("¿Qué significa el error CVS-4031?") == ["que", "significa", "el", "error", "cvs-4031"]
    assert tokenize("delivery_timeout_ms, versión 3.4 y pagos.orden.creada.") == [
        "delivery_timeout_ms",
        "version",
        "3.4",
        "y",
        "pagos.orden.creada",
    ]


def test_ensemble_merges_the_same_chunk_by_id():
    vector = FakeRetriever(docs=[_doc("a"), _doc("b", "b (vector)")])
    bm25 = FakeRetriever(docs=[_doc("b", "b (bm25)"), _doc("c")])
    ensemble = EnsembleRetriever(retrievers=[vector, bm25], weights=[0.5, 0.5], id_key="id")

    docs = ensemble.invoke("query")

    # 'b' is returned by both retrievers, so its fused score puts it first and it appears once.
    assert [d.metadata["id"] for d in docs] == ["b", "a", "c"]
    assert docs[0].page_content == "b (vector)"


def _rag_with(retrievers: dict[str, BaseRetriever], k: int) -> RAGSystem:
    # Skips __init__, which connects to Pinecone; retrieve() only needs k and the retrievers.
    rag = RAGSystem.__new__(RAGSystem)
    rag.k = k
    rag._retrievers = retrievers
    return rag


def test_retrieve_cuts_to_k_and_uses_the_mode():
    rag = _rag_with(
        {
            "hybrid": FakeRetriever(docs=[_doc("a"), _doc("b"), _doc("c")]),
            "vector": FakeRetriever(docs=[_doc("v")]),
            "bm25": FakeRetriever(docs=[_doc("x"), _doc("y"), _doc("z")]),
        },
        k=2,
    )

    assert [d.metadata["id"] for d in rag.retrieve("query")] == ["a", "b"]
    assert [d.metadata["id"] for d in rag.retrieve("query", mode="vector")] == ["v"]
    assert [d.metadata["id"] for d in rag.retrieve("query", mode="bm25")] == ["x", "y"]


@pytest.mark.parametrize("query", ["", "   "])
def test_retrieve_rejects_empty_queries(query):
    rag = _rag_with({}, k=5)
    with pytest.raises(ValueError):
        rag.retrieve(query)


def test_retrieve_rejects_unknown_modes():
    rag = _rag_with({"hybrid": FakeRetriever(docs=[])}, k=5)
    with pytest.raises(ValueError, match="mode must be one of"):
        rag.retrieve("query", mode="hibrido")


@pytest.mark.parametrize("k", [0, -1])
def test_rag_system_rejects_non_positive_k(k):
    # Fails before any Pinecone or OpenAI call.
    with pytest.raises(ValueError, match="k must be greater than 0"):
        RAGSystem(k=k)
