import pytest
from finrag_core.config import Settings
from finrag_core.schemas import (
    Block,
    BlockKind,
    DocLayout,
    DocumentMetadata,
    ParsedDocument,
    Section,
    SourceType,
)
from ingestion.chunking import SectionChunker, get_chunker


def _doc(*blocks: Block, layout: DocLayout = DocLayout.SEC_ITEMS) -> ParsedDocument:
    meta = DocumentMetadata(source=SourceType.SEC_EDGAR, source_doc_id="acc", ticker="T")
    return ParsedDocument(
        metadata=meta, layout=layout, sections=[Section(name="Item 7", blocks=list(blocks))]
    )


def _body(chunk) -> str:
    return chunk.text


def test_short_section_is_one_chunk():
    text = "First paragraph.\n\nSecond paragraph."
    assert SectionChunker(200, 20)._split_text(text) == [text]


def test_paragraphs_are_packed_up_to_the_limit():
    paras = [f"Paragraph {i} " + "x" * 80 for i in range(10)]
    chunks = SectionChunker(300, 0)._split_text("\n\n".join(paras))
    assert all(len(c) <= 300 for c in chunks)
    assert chunks[0] == "\n\n".join(paras[:3])  # 3 × 92 + 2 × 2 = 280; a 4th would not fit
    assert "\n\n".join(chunks) == "\n\n".join(paras)  # nothing lost, no overlap


def test_overlap_repeats_the_end_of_the_previous_chunk_at_a_word_boundary():
    words = " ".join(f"word{i}." for i in range(200))
    chunks = SectionChunker(300, 50)._split_text(words)
    assert all(len(c) <= 300 for c in chunks)
    for prev, nxt in zip(chunks, chunks[1:], strict=False):
        head = nxt.split(" ")[0]
        assert head in prev.split(" ")[-8:]  # starts with one of the last words of prev


def test_long_paragraph_falls_back_to_sentences_and_words():
    sentence = "This sentence is about forty characters. "
    long_sentence = " ".join(["word"] * 200)  # 999 chars, no full stop
    chunks = SectionChunker(250, 0)._split_text(sentence * 20 + long_sentence)
    assert all(len(c) <= 250 for c in chunks)
    assert chunks[0].startswith("This sentence") and chunks[-1].endswith("word")


def test_word_longer_than_a_chunk_is_sliced():
    chunks = SectionChunker(200, 0)._split_text("a" * 450)
    assert [len(c) for c in chunks] == [200, 200, 50]


def test_long_table_is_split_by_rows_with_the_header_repeated():
    header = "| Year | Revenue |\n| --- | --- |"
    rows = [f"| {2000 + i} | {i * 1000:,} |" for i in range(40)]
    pieces = SectionChunker(200, 0)._split_table("\n".join([header, *rows]))
    assert len(pieces) > 1 and all(len(p) <= 200 for p in pieces)
    assert all(p.startswith(header + "\n") for p in pieces)
    assert [r for p in pieces for r in p.split("\n")[2:]] == rows  # every row once, in order


def test_short_table_is_kept_whole():
    table = "| a | b |\n| --- | --- |\n| 1 | 2 |"
    assert SectionChunker(200, 0)._split_table(table) == [table]


def test_chunks_respect_the_size_limit():
    text = "\n\n".join("Sentence number one is here. " * 5 for _ in range(10))
    table = "| a | b |\n| --- | --- |\n" + "\n".join(f"| {i} | {i} |" for i in range(100))
    chunks = SectionChunker(500, 0).chunk(
        _doc(Block(text=text), Block(kind=BlockKind.TABLE, text=table))
    )
    assert len(chunks) > 2 and all(len(_body(c)) <= 500 for c in chunks)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert any(c.is_table for c in chunks) and any(not c.is_table for c in chunks)


def test_get_chunker_passes_the_settings(monkeypatch):
    settings = Settings(chunk_max_chars=700, chunk_overlap_chars=70)
    monkeypatch.setattr("ingestion.chunking.section_chunker.get_settings", lambda: settings)
    chunker = get_chunker()
    assert (chunker.max_chars, chunker.overlap) == (700, 70)


def test_unstructured_document_keeps_tables_apart():
    table = "| a | b |\n| --- | --- |\n| 1 | 2 |"
    doc = _doc(
        Block(text="Intro."),
        Block(kind=BlockKind.TABLE, text=table),
        Block(text="Outro."),
        layout=DocLayout.UNSTRUCTURED,
    )
    assert [(c.is_table, _body(c)) for c in SectionChunker(500, 0).chunk(doc)] == [
        (False, "Intro."),
        (True, table),
        (False, "Outro."),
    ]


def test_overlap_must_be_less_than_half_the_size():
    with pytest.raises(ValueError):
        Settings(chunk_max_chars=1000, chunk_overlap_chars=600)
    with pytest.raises(ValueError):
        SectionChunker(max_chars=1000, overlap=500)


def test_context_header_is_kept_apart_from_text_and_prepended_for_embedding():
    doc = _doc(Block(kind=BlockKind.TEXT, text="Body.", subheading="Liquidity"))
    (chunk,) = SectionChunker(500, 0).chunk(doc)
    assert chunk.text == "Body."
    assert chunk.context_header.endswith("Item 7 › Liquidity")
    assert chunk.embed_text == f"[{chunk.context_header}]\nBody."
    assert chunk.payload()["context_header"] == chunk.context_header
