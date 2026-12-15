import hashlib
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
    # Only the v3 models accept `dimensions`; older ones fail with it and always return their native size.
    supports_dimensions = settings.embedding_model.startswith("text-embedding-3")
    dimensions = settings.embedding_dimension if supports_dimensions else None
    return OpenAIEmbeddings(model=settings.embedding_model, dimensions=dimensions)


def namespace_count(index: Any, namespace: str) -> int:
    stats = index.describe_index_stats().namespaces.get(namespace)
    return stats.vector_count if stats else 0


def clear_namespace(index: Any, namespace: str) -> None:
    # Deleting a namespace that does not exist yet may fail, so only existing ones are cleared.
    if namespace_count(index, namespace):
        index.delete(delete_all=True, namespace=namespace)
        wait_for_count(index, namespace, 0)


def build_records(chunks: list[Document]) -> list[dict[str, Any]]:
    """Embed the chunks into Pinecone records with their text and metadata, using the chunk id as the vector id."""
    vectors = get_embeddings().embed_documents([chunk.page_content for chunk in chunks])
    return [
        {
            "id": chunk.metadata["id"],
            "values": vector,
            "metadata": {**_pinecone_metadata(chunk.metadata), TEXT_KEY: chunk.page_content},
        }
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]


def upsert_records(index: Any, records: list[dict[str, Any]], namespace: str) -> None:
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


# Index tags act as the index identity: the embedding model and, per namespace, a hash of the ingested corpus.
MODEL_TAG = "embedding_model"


def corpus_tag(namespace: str) -> str:
    return f"corpus_{namespace}"


def corpus_fingerprint(chunks: list[Document]) -> str:
    """Hash of the chunk ids and texts; it changes when the documents or the chunking change."""
    digest = hashlib.sha256()
    for chunk in chunks:
        digest.update(f"{chunk.metadata['id']}\0{chunk.page_content}\0".encode())
    return digest.hexdigest()


def index_tags() -> dict[str, str]:
    return dict(get_client().describe_index(get_settings().index_name).tags or {})


def check_model(tags: dict[str, str]) -> None:
    """Vectors from another embedding model are meaningless here even if the dimension matches."""
    indexed, configured = tags.get(MODEL_TAG), get_settings().embedding_model
    if indexed is not None and indexed != configured:
        raise RuntimeError(
            f"Index '{get_settings().index_name}' was built with embedding model {indexed!r} but {configured!r} "
            "is configured: use another INDEX_NAME or delete the index."
        )


def record_index_state(namespace: str, fingerprint: str) -> None:
    """Store the embedding model and the namespace's corpus hash; an empty fingerprint deletes the corpus tag."""
    get_client().configure_index(
        get_settings().index_name, tags={MODEL_TAG: get_settings().embedding_model, corpus_tag(namespace): fingerprint}
    )


def check_index_state(namespace: str, chunks: list[Document]) -> None:
    """Fail when the index uses another embedding model or its namespace was not ingested from these chunks."""
    tags = index_tags()
    check_model(tags)
    if tags.get(corpus_tag(namespace)) != corpus_fingerprint(chunks):
        raise RuntimeError(
            f"Namespace '{namespace}' is empty or was not ingested from the current data/: run `python ingest.py`."
        )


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
