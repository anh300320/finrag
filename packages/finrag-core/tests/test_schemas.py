from finrag_core.schemas import Chunk, DocumentMetadata, FormType, RawDocument, SourceType


def _meta() -> DocumentMetadata:
    return DocumentMetadata(
        source=SourceType.SEC_EDGAR,
        source_doc_id="0000320193-24-000123",
        ticker="AAPL",
        form_type=FormType.TEN_K,
        fiscal_year=2024,
    )


def test_chunk_payload_is_flat_and_filterable():
    c = Chunk(chunk_id="x:0", text="hello", section="Item 7", chunk_index=0, metadata=_meta())
    p = c.payload()
    assert p["ticker"] == "AAPL"
    assert p["form_type"] == "10-K"
    assert p["fiscal_year"] == 2024


def test_content_hash_stable():
    a = RawDocument(metadata=_meta(), content=b"abc")
    b = RawDocument(metadata=_meta(), content=b"abc")
    assert a.content_hash == b.content_hash
