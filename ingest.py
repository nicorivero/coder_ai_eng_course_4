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
from vectorstore import clear_namespace, get_index, upsert_chunks, wait_for_count

logger = logging.getLogger(__name__)

SUPPORTED_SUFFIXES = {".md"}
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*$")


def _parse_front_matter(text: str) -> tuple[dict, str]:
    """Split the optional YAML front-matter (category, tags) from the Markdown body."""
    match = FRONT_MATTER.match(text)
    if not match:
        return {}, text
    return yaml.safe_load(match.group(1)) or {}, text[match.end() :].lstrip()


def load_documents(data_dir: Path | None = None) -> list[Document]:
    """Read every .md file as a Document tagged with its file name, category and tags."""
    data_dir = Path(data_dir or get_settings().data_dir)
    paths = sorted(p for p in data_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES)
    if not paths:
        raise ValueError(f"No .md files found in {data_dir}")
    docs = []
    for path in paths:
        front, body = _parse_front_matter(path.read_text(encoding="utf-8"))
        metadata = {
            "source": path.name,
            "category": str(front.get("category", "general")),
            "tags": [str(tag) for tag in front.get("tags", [])],
        }
        docs.append(Document(page_content=body, metadata=metadata))
    return docs


def _headings(text: str) -> tuple[list[int], list[str]]:
    """Offsets and titles of the Markdown headings, skipping '#' comment lines inside code blocks."""
    offsets, titles, in_code, pos = [], [], False, 0
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            in_code = not in_code
        elif not in_code and (match := HEADING.match(line)):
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

    index = get_index()
    # Full rebuild: the corpus is small and it leaves no orphan chunks from edited or removed files.
    clear_namespace(index, settings.namespace)
    upsert_chunks(index, chunks, settings.namespace)
    wait_for_count(index, settings.namespace, len(chunks))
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
