import logging
import time
from functools import lru_cache
from typing import Any

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langchain_openai import OpenAIEmbeddings
from pinecone import Pinecone

from config import get_settings, require_env

logger = logging.getLogger(__name__)

# Metadata key holding the chunk text, so a query returns the content without a second lookup.
TEXT_KEY = "text"


@lru_cache(maxsize=1)
def get_client() -> Pinecone:
    return Pinecone(api_key=require_env("PINECONE_API_KEY"))


def get_index() -> Any:
    return get_client().index(get_settings().index_name)


@lru_cache(maxsize=1)
def get_embeddings() -> OpenAIEmbeddings:
    """Single embeddings factory for ingest and query; `dimensions` keeps vectors the same size as the index."""
    require_env("OPENAI_API_KEY")
    settings = get_settings()
    return OpenAIEmbeddings(model=settings.embedding_model, dimensions=settings.embedding_dimension)


def namespace_count(index: Any, namespace: str) -> int:
    stats = index.describe_index_stats().namespaces.get(namespace)
    return stats.vector_count if stats else 0


def clear_namespace(index: Any, namespace: str) -> None:
    # Deleting a namespace that does not exist yet may fail, so only existing ones are cleared.
    if namespace_count(index, namespace):
        index.delete(delete_all=True, namespace=namespace)
        wait_for_count(index, namespace, 0)


def upsert_chunks(index: Any, chunks: list[Document], namespace: str) -> None:
    """Embed the chunks and upsert them with their text and metadata, using the chunk id as the vector id."""
    vectors = get_embeddings().embed_documents([chunk.page_content for chunk in chunks])
    records = [
        {
            "id": chunk.metadata["id"],
            "values": vector,
            "metadata": {**_pinecone_metadata(chunk.metadata), TEXT_KEY: chunk.page_content},
        }
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
    response = index.upsert(vectors=records, namespace=namespace, batch_size=get_settings().upsert_batch_size)
    # With batch_size the SDK reports failed batches instead of raising.
    if getattr(response, "has_errors", False):
        raise RuntimeError(f"Pinecone rejected part of the upsert: {response.failed_items}")


def _pinecone_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    # Pinecone only accepts strings, numbers, booleans and lists of strings; the id is already the vector id.
    return {key: value for key, value in metadata.items() if key != "id" and value is not None}


def wait_for_count(index: Any, namespace: str, expected: int, timeout_s: float = 60.0) -> None:
    """Pinecone is eventually consistent: wait until the namespace reports every upserted vector."""
    deadline = time.monotonic() + timeout_s
    while (count := namespace_count(index, namespace)) != expected:
        if time.monotonic() > deadline:
            raise TimeoutError(f"Namespace '{namespace}' has {count} vectors after {timeout_s}s; expected {expected}.")
        time.sleep(2)


class PineconeRetriever(BaseRetriever):
    """Semantic retriever over a Pinecone namespace, built on the native SDK."""

    index: Any
    namespace: str
    k: int

    def _get_relevant_documents(self, query: str, *, run_manager: CallbackManagerForRetrieverRun) -> list[Document]:
        vector = get_embeddings().embed_query(query)
        result = self.index.query(vector=vector, top_k=self.k, namespace=self.namespace, include_metadata=True)
        docs = []
        for match in result.matches:
            metadata = dict(match.metadata or {})
            text = metadata.pop(TEXT_KEY, "")
            docs.append(Document(id=match.id, page_content=text, metadata={**metadata, "id": match.id, "score": match.score}))
        return docs
