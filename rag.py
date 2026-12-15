import logging
import re
import unicodedata
from typing import Literal

from langchain_classic.retrievers import EnsembleRetriever
from langchain_community.retrievers import BM25Retriever
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

from config import get_settings
from ingest import load_documents, split_documents
from vectorstore import PineconeRetriever, get_index, namespace_count

logger = logging.getLogger(__name__)

Mode = Literal["hybrid", "vector", "bm25"]

# Keeps technical terms whole: error codes (cvs-4031), options (linger_ms), versions (3.4) and topic names.
TOKEN = re.compile(r"[a-z0-9_]+(?:[-.][a-z0-9_]+)*")


def tokenize(text: str) -> list[str]:
    """BM25 tokenizer: casefold and strip accents so 'Qué'/'que' match, without splitting technical terms."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return TOKEN.findall(ascii_text.casefold())


class RAGSystem:
    """Hybrid retrieval: BM25 (lexical) and Pinecone (semantic) fused by an EnsembleRetriever."""

    def __init__(self, k: int | None = None) -> None:
        settings = get_settings()
        self.k = k or settings.top_k
        index = get_index()
        if namespace_count(index, settings.namespace) == 0:
            raise RuntimeError(f"Namespace '{settings.namespace}' is empty: run `python ingest.py` first.")

        # The BM25 corpus lives in memory; the same splitter yields the same 'file#n' ids stored in Pinecone.
        chunks = split_documents(load_documents())
        self.bm25_retriever = BM25Retriever.from_documents(chunks, k=self.k, preprocess_func=tokenize)
        self.vector_retriever = PineconeRetriever(index=index, namespace=settings.namespace, k=self.k)
        # id_key merges a chunk returned by both retrievers instead of counting it twice.
        self.ensemble = EnsembleRetriever(
            retrievers=[self.vector_retriever, self.bm25_retriever],
            weights=[settings.vector_weight, settings.bm25_weight],
            id_key="id",
        )
        self._retrievers: dict[Mode, BaseRetriever] = {
            "hybrid": self.ensemble,
            "vector": self.vector_retriever,
            "bm25": self.bm25_retriever,
        }
        logger.info("RAGSystem listo: %d fragmentos en el corpus BM25, top_k=%d", len(chunks), self.k)

    def retrieve(self, query: str, mode: Mode = "hybrid") -> list[Document]:
        """Return the top-k chunks for the query; the ensemble returns the union of both lists, so it is cut to k."""
        if not query or not query.strip():
            raise ValueError("query must not be empty")
        return self._retrievers[mode].invoke(query.strip())[: self.k]
