"""Download -> index, end to end, with SQLite and fakes instead of the network,
Postgres, Qdrant and the embedding model."""

from datetime import date

import pytest
from finrag_core.config import get_settings
from finrag_core.db import DocumentRecord, get_session, init_db
from finrag_core.db.session import get_engine
from finrag_core.schemas import (
    DocumentMetadata,
    FormType,
    ParsedDocument,
    RawDocument,
    SourceType,
)
from finrag_core.storage.parsed import get_parsed_report_storage
from finrag_core.storage.raw import get_sec_report_storage
from ingestion.parsers import PARSER_VERSION
from ingestion.pipeline import Indexer, download_source, parse_downloaded
from ingestion.pipeline import index as index_module
from ingestion.sources.sec_edgar import SecEdgarSource
from sqlalchemy import select

HTML = b"<html><body><p>Item 1A. Risk Factors</p><p>Supply chain risk.</p></body></html>"


def _meta(ticker: str, acc: str, filed: date) -> DocumentMetadata:
    return DocumentMetadata(
        source=SourceType.SEC_EDGAR,
        source_doc_id=acc,
        ticker=ticker,
        company_name=f"{ticker} Inc.",
        form_type=FormType.TEN_K,
        fiscal_year=2026,
        fiscal_period="FY",
        filing_date=filed,
        url=f"https://example.com/{acc}",
    )


class FakeSec(SecEdgarSource):
    def __init__(self, docs: list[DocumentMetadata]):
        super().__init__("FinRAG test test@example.com")
        self.docs = docs
        self.fetched: list[str] = []

    def discover(self, start_date=None, end_date=None, forms=None, tickers=None):
        yield from self.docs

    def fetch(self, meta):
        self.fetched.append(meta.source_doc_id)
        marker = f"<p>{meta.source_doc_id}</p></body>".encode()
        return RawDocument(metadata=meta, content=HTML.replace(b"</body>", marker))


class FakeStore:
    def __init__(self):
        self.chunks = {}

    def ensure_collection(self):
        pass

    def delete_document(self, doc_id):
        self.chunks.pop(doc_id, None)

    def upsert(self, chunks, vectors):
        for c in chunks:
            self.chunks.setdefault(c.metadata.source_doc_id, []).append(c)


class FakeEmbedder:
    def embed_documents(self, texts):
        return [[0.0] for _ in texts]


CACHED = (get_settings, get_engine, get_sec_report_storage, get_parsed_report_storage)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("DATASET_ROOT", str(tmp_path / "datasets"))
    for cached in CACHED:
        cached.cache_clear()
    init_db()
    store = FakeStore()
    monkeypatch.setattr(index_module, "QdrantVectorStore", lambda *args: store)
    monkeypatch.setattr(index_module, "FastEmbedEmbedder", lambda *args: FakeEmbedder())
    yield store
    for cached in CACHED:
        cached.cache_clear()


def index_pending(**kwargs):
    return Indexer(get_settings()).index_pending(**kwargs)


def _statuses() -> dict[str, str]:
    with get_session() as s:
        return {r.source_doc_id: r.status for r in s.scalars(select(DocumentRecord))}


def test_download_then_index(env, tmp_path):
    src = FakeSec(
        [_meta("AAPL", "acc-1", date(2026, 11, 23)), _meta("MSFT", "acc-2", date(2026, 11, 23))]
    )

    stats = download_source(src)
    assert stats.downloaded == 2
    assert (tmp_path / "datasets/10K_REPORT/2026/11/23/10k_report.20261123.AAPL.acc-1").is_file()
    assert _statuses() == {"acc-1": "fetched", "acc-2": "fetched"}
    assert env.chunks == {}  # nothing indexed until step 2 runs

    stats = index_pending()
    assert (stats.indexed, stats.failed) == (2, 0)
    assert _statuses() == {"acc-1": "indexed", "acc-2": "indexed"}
    chunk = env.chunks["acc-1"][0]
    assert chunk.metadata.company_name == "AAPL Inc."  # metadata rebuilt from the DB
    assert "Supply chain" in " ".join(c.text for c in env.chunks["acc-1"])

    assert index_pending().pending == 0  # nothing left to do


def test_download_skips_files_already_on_disk(env):
    src = FakeSec([_meta("AAPL", "acc-1", date(2026, 11, 23))])
    download_source(src)
    assert download_source(src).skipped == 1
    assert src.fetched == ["acc-1"]
    download_source(src, force=True)
    assert src.fetched == ["acc-1", "acc-1"]


def test_two_filings_same_ticker_same_day_are_both_indexed(env):
    on = date(2026, 11, 23)
    download_source(FakeSec([_meta("AAPL", "acc-1", on), _meta("AAPL", "acc-2", on)]))
    stats = index_pending()
    assert (stats.indexed, stats.failed) == (2, 0)
    assert "acc-1" in " ".join(
        c.text for c in env.chunks["acc-1"]
    )  # each record kept its own bytes
    assert "acc-2" in " ".join(c.text for c in env.chunks["acc-2"])


def test_index_fails_when_raw_file_changed(env, tmp_path):
    download_source(FakeSec([_meta("AAPL", "acc-1", date(2026, 11, 23))]))
    (tmp_path / "datasets/10K_REPORT/2026/11/23/10k_report.20261123.AAPL.acc-1").write_bytes(b"x")
    stats = index_pending()
    assert (stats.indexed, stats.failed) == (0, 1)
    assert "Re-download" in stats.errors[0]


def test_retry_failed_and_reindex(env, tmp_path):
    download_source(FakeSec([_meta("AAPL", "acc-1", date(2026, 11, 23))]))
    raw = tmp_path / "datasets/10K_REPORT/2026/11/23/10k_report.20261123.AAPL.acc-1"
    original = raw.read_bytes()
    raw.write_bytes(b"corrupted")
    assert index_pending().failed == 1
    assert index_pending().pending == 0  # failed rows wait for --retry-failed

    raw.write_bytes(original)
    assert index_pending(retry_failed=True).indexed == 1
    assert index_pending(reindex=True).indexed == 1


PARSED = "datasets/10K_PARSED/2026/11/23/10k_parsed.20261123.AAPL.acc-1.json"


def test_index_saves_parsed_json(env, tmp_path):
    download_source(FakeSec([_meta("AAPL", "acc-1", date(2026, 11, 23))]))
    index_pending()
    doc = ParsedDocument.model_validate_json((tmp_path / PARSED).read_bytes())
    assert doc.metadata.source_doc_id == "acc-1"
    assert doc.parser_version == PARSER_VERSION
    assert "Supply chain" in " ".join(b.text for b in doc.sections[0].blocks)


def test_parse_only_saves_json_without_indexing(env, tmp_path):
    download_source(FakeSec([_meta("AAPL", "acc-1", date(2026, 11, 23))]))
    stats = parse_downloaded(workers=1)
    assert (stats.parsed, stats.failed) == (1, 0)
    assert stats.layouts == {"unstructured": 1}
    assert (tmp_path / PARSED).is_file()
    assert env.chunks == {}
    assert _statuses() == {"acc-1": "fetched"}
