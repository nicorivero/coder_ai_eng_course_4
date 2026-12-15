import bisect
import logging
import re
from pathlib import Path

import yaml
from dotenv import load_dotenv
from langchain_core.documents import Document
from langchain_text_splitters import Language, RecursiveCharacterTextSplitter

from config import configure_logging, get_settings
from init_index import ensure_index
from vectorstore import (
    build_records,
    clear_namespace,
    corpus_fingerprint,
    get_index,
    record_index_state,
    upsert_records,
    wait_for_count,
)

logger = logging.getLogger(__name__)

SUPPORTED_SUFFIXES = {".md"}
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def _parse_front_matter(text: str) -> tuple[dict, str]:
    """Split the optional YAML front-matter (category, tags) from the Markdown body."""
    match = FRONT_MATTER.match(text)
    if not match:
        return {}, text
    front = yaml.safe_load(match.group(1)) or {}
    if not isinstance(front, dict):
        raise ValueError(f"Front-matter must be a YAML mapping, got {type(front).__name__}")
    return front, text[match.end() :].lstrip()


def _as_str_list(value: object) -> list[str]:
    # YAML gives None for an empty key and a plain string for a single unbracketed tag.
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(item) for item in value]


def markdown_paths(data_dir: Path) -> list[Path]:
    return sorted(p for p in data_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES)


def load_documents(data_dir: Path | None = None) -> list[Document]:
    """Read every .md file as a Document tagged with its file name, category and tags."""
    data_dir = Path(data_dir or get_settings().data_dir)
    paths = markdown_paths(data_dir)
    if not paths:
        raise ValueError(f"No .md files found in {data_dir}")
    # File names become Pinecone ids, which must be ASCII; rejecting avoids colliding ids that normalizing could create.
    non_ascii = [path.name for path in paths if not path.name.isascii()]
    if non_ascii:
        raise ValueError(f"File names must be ASCII (they become Pinecone ids): {non_ascii}")
    docs = []
    for path in paths:
        try:
            # utf-8-sig drops a BOM, which would otherwise hide the front-matter from FRONT_MATTER.
            front, body = _parse_front_matter(path.read_text(encoding="utf-8-sig"))
        except ValueError as e:
            raise ValueError(f"{path.name}: {e}") from e
        metadata = {
            "source": path.name,
            "category": str(front.get("category") or "general"),
            "tags": _as_str_list(front.get("tags")),
        }
        docs.append(Document(page_content=body, metadata=metadata))
    return docs


def _headings(text: str) -> tuple[list[int], list[str]]:
    """Offsets and titles of the Markdown headings, skipping '#' comment lines inside code blocks."""
    offsets, titles, fence, pos = [], [], None, 0
    for line in text.splitlines(keepends=True):
        if marker := FENCE.match(line):
            if fence is None:
                fence = marker.group(1)
            # CommonMark: only the same character, at least as long and with no info string, closes the block.
            elif marker.group(1)[0] == fence[0] and len(marker.group(1)) >= len(fence) and not marker.group(2).strip():
                fence = None
        elif fence is None and (match := HEADING.match(line)):
            offsets.append(pos)
            titles.append(match.group(1))
        pos += len(line)
    return offsets, titles


def split_documents(docs: list[Document]) -> list[Document]:
    """Split by tokens, preferring Markdown headings as cut points; ids are 'file#n' and 'page' is the section."""
    settings = get_settings()
    splitter = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
        encoding_name=settings.token_encoding,
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
        separators=RecursiveCharacterTextSplitter.get_separators_for_language(Language.MARKDOWN),
        # The Markdown separators are regex patterns (e.g. heading levels); without this they never match.
        is_separator_regex=True,
    )
    chunks: list[Document] = []
    for doc in docs:
        offsets, titles = _headings(doc.page_content)
        start = 0
        for i, chunk in enumerate(splitter.split_documents([doc])):
            # add_start_index mixes token overlap with char lengths, so the start is located here instead.
            start = doc.page_content.find(chunk.page_content, start)
            if start < 0:
                raise ValueError(f"Chunk {i} of {doc.metadata['source']} not found in its document")
            chunk.metadata["start_index"] = start
            # Markdown has no pages, so 'page' is the last heading at or before the chunk start.
            pos = bisect.bisect_right(offsets, start) - 1
            chunk.metadata["page"] = titles[pos] if pos >= 0 else doc.metadata["source"]
            chunk.metadata["id"] = f"{doc.metadata['source']}#{i}"
            chunks.append(chunk)
    return chunks


def ingest(data_dir: Path | None = None) -> int:
    """Rebuild the namespace from the documents; returns how many chunks were indexed."""
    settings = get_settings()
    ensure_index()
    docs = load_documents(data_dir)
    chunks = split_documents(docs)

    # Embed before touching the index, so an embeddings failure leaves the current namespace intact.
    records = build_records(chunks)
    index = get_index()
    # The old fingerprint is dropped first, so a rebuild cut short is never taken as in sync with data/.
    record_index_state(settings.namespace, "")
    # Full rebuild: the corpus is small and it leaves no orphan chunks from edited or removed files.
    clear_namespace(index, settings.namespace)
    upsert_records(index, records, settings.namespace)
    wait_for_count(index, settings.namespace, len(chunks))
    record_index_state(settings.namespace, corpus_fingerprint(chunks))
    logger.info(
        "Ingesta completa: %d documentos, %d fragmentos en el índice '%s' (namespace '%s')",
        len(docs),
        len(chunks),
        settings.index_name,
        settings.namespace,
    )
    return len(chunks)


if __name__ == "__main__":
    load_dotenv()
    configure_logging()
    ingest()
