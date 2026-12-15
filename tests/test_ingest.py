import pytest
from langchain_core.documents import Document

from ingest import _headings, _parse_front_matter, load_documents, split_documents


def _paragraph(n: int, word: str = "data") -> str:
    return " ".join([word] * n)


def _doc(body: str) -> Document:
    return Document(page_content=body, metadata={"source": "doc.md", "category": "api", "tags": ["a", "b"]})


# Long section with distinct words, so the splitter falls back to word-level cuts that overlap.
LONG_BODY = (
    "# Guía\n\n"
    f"{_paragraph(20)}\n\n"
    "## Sección A\n\n"
    "```bash\n"
    "# comentario de bash\n"
    "corvusctl topic create pagos\n"
    "```\n\n"
    f"{' '.join(f't{i}' for i in range(75))}\n\n"
    "## Sección B\n\n"
    f"{_paragraph(20)}\n"
)


def test_parse_front_matter_splits_metadata_and_body():
    text = "---\ncategory: api\ntags: [a, b]\n---\n\n# Título\n"
    assert _parse_front_matter(text) == ({"category": "api", "tags": ["a", "b"]}, "# Título\n")


def test_parse_front_matter_without_block_returns_text_unchanged():
    text = "# Título\n\nTexto\n"
    assert _parse_front_matter(text) == ({}, text)


def test_headings_ignore_comments_inside_code_blocks():
    text = "# T1\n\n```bash\n# not a heading\n```\n\n## T2\n\n### T3\n"
    offsets, titles = _headings(text)
    assert titles == ["T1", "T2", "T3"]
    assert offsets == [0, text.index("## T2"), text.index("### T3")]


def test_split_documents_ids_offsets_and_pages(small_settings):
    small_settings()
    chunks = split_documents([_doc(LONG_BODY)])

    assert len(chunks) > 3
    assert [c.metadata["id"] for c in chunks] == [f"doc.md#{i}" for i in range(len(chunks))]

    real_headings = [(LONG_BODY.index(h), t) for h, t in [("# Guía", "Guía"), ("## Sección A", "Sección A"), ("## Sección B", "Sección B")]]
    starts = [c.metadata["start_index"] for c in chunks]
    assert starts == sorted(starts)
    for chunk, start in zip(chunks, starts):
        # Regression: the splitter's own add_start_index returns -1 when chunks overlap.
        assert start >= 0
        assert LONG_BODY[start : start + len(chunk.page_content)] == chunk.page_content
        expected_page = [title for offset, title in real_headings if offset <= start][-1]
        assert chunk.metadata["page"] == expected_page
        assert chunk.metadata["source"] == "doc.md"
        assert chunk.metadata["category"] == "api"
        assert chunk.metadata["tags"] == ["a", "b"]


def test_split_documents_cuts_at_markdown_headings(small_settings):
    # Each section fits in a chunk but two do not; without is_separator_regex the cuts land mid-section.
    small_settings(chunk_overlap=0)
    body = "\n\n".join(f"## Sección {n}\n\n{_paragraph(20)}\n\n{_paragraph(20)}" for n in range(1, 5))
    chunks = split_documents([_doc(body)])

    assert [c.page_content.splitlines()[0] for c in chunks] == [f"## Sección {n}" for n in range(1, 5)]
    assert [c.metadata["page"] for c in chunks] == [f"Sección {n}" for n in range(1, 5)]


def test_load_documents_reads_markdown_with_front_matter(tmp_path):
    (tmp_path / "a.md").write_text("---\ncategory: api\ntags: [x]\n---\n\n# A\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("# B\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")

    docs = load_documents(tmp_path)

    assert [d.metadata["source"] for d in docs] == ["a.md", "b.md"]
    assert docs[0].page_content == "# A\n"
    assert docs[0].metadata == {"source": "a.md", "category": "api", "tags": ["x"]}
    assert docs[1].metadata == {"source": "b.md", "category": "general", "tags": []}


def test_load_documents_fails_without_markdown(tmp_path):
    (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")
    with pytest.raises(ValueError, match="No .md files"):
        load_documents(tmp_path)
