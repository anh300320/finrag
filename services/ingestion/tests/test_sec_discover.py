"""SEC discovery from the daily index. No network: _get is faked per URL."""

from datetime import date

import pytest
from ingestion.sources.sec_edgar import (
    SecEdgarSource,
    _index_file_date,
    _quarters,
    parse_master_index,
)

DAILY = "https://www.sec.gov/Archives/edgar/daily-index"


def _master(*rows: str) -> bytes:
    header = (
        "Description:           Daily Index of EDGAR Dissemination Feed by Company Name\n"
        "Last Data Received:    Nov 23, 2026\n\n"
        "CIK|Company Name|Form Type|Date Filed|File Name\n"
        "--------------------------------------------------------------------------------\n"
    )
    return (header + "\n".join(rows) + "\n").encode("latin-1")


def _row(cik: int, company: str, form: str, day: str, acc: str) -> str:
    return f"{cik}|{company}|{form}|{day}|edgar/data/{cik}/{acc}.txt"


INDEX_FILES = {
    # 2026 Q4: Nov 20 (Fri), Nov 23 (Mon); Nov 21/22 weekend have no file
    "2026/QTR4/master.20261120.idx": _master(
        _row(320193, "Apple Inc.", "10-K", "20261120", "0000320193-26-000001"),
        _row(789019, "MICROSOFT CORP", "8-K", "20261120", "0000789019-26-000002"),
    ),
    "2026/QTR4/master.20261123.idx": _master(
        _row(320193, "Apple Inc.", "10-K/A", "20261123", "0000320193-26-000003"),
        _row(789019, "MICROSOFT CORP", "10-Q", "20261123", "0000789019-26-000004"),
        _row(1234567, "Private Co LLC", "10-K", "20261123", "0001234567-26-000005"),
    ),
    # 2027 Q1
    "2027/QTR1/master.20270104.idx": _master(
        _row(320193, "Apple Inc.", "10-Q", "20270104", "0000320193-27-000006"),
    ),
}

SUBMISSIONS = {
    "0000320193": {
        "tickers": ["AAPL"],
        "name": "Apple Inc.",
        "rows": [
            ("0000320193-26-000001", "aapl-10k.htm", "2026-09-27"),
            ("0000320193-26-000003", "aapl-10ka.htm", "2026-09-27"),
            ("0000320193-27-000006", "aapl-10q.htm", "2026-12-27"),
        ],
    },
    "0000789019": {
        "tickers": ["MSFT"],
        "name": "MICROSOFT CORP",
        "rows": [
            ("0000789019-26-000002", "msft-8k.htm", ""),
            ("0000789019-26-000004", "msft-10q.htm", "2026-09-30"),
        ],
    },
    "0001234567": {
        "tickers": [],
        "name": "Private Co LLC",
        "rows": [
            ("0001234567-26-000005", "private-10k.htm", "2026-06-30"),
        ],
    },
}


class FakeResponse:
    def __init__(self, data=None, content=b""):
        self._data, self.content = data, content

    def json(self):
        return self._data


class RecordingSource(SecEdgarSource):
    """Remembers every URL it requested."""

    requested: list[str]


@pytest.fixture
def src(monkeypatch):
    s = RecordingSource("FinRAG test test@example.com")
    s.requested = []

    def fake_get(url):
        s.requested.append(url)
        if url.endswith("company_tickers.json"):
            return FakeResponse(
                {
                    "0": {"ticker": "AAPL", "cik_str": 320193, "title": "Apple Inc."},
                    "1": {"ticker": "MSFT", "cik_str": 789019, "title": "Microsoft Corp"},
                }
            )
        if url.startswith(DAILY):
            path = url[len(DAILY) + 1 :]
            if path.endswith("index.json"):
                folder = path.removesuffix("index.json")
                items = [
                    {"name": k.rsplit("/", 1)[1], "type": "file"}
                    for k in INDEX_FILES
                    if k.startswith(folder)
                ]
                items.append({"name": "form.20261123.idx", "type": "file"})  # ignored
                return FakeResponse({"directory": {"item": items}})
            return FakeResponse(content=INDEX_FILES[path])
        if "/submissions/CIK" in url:
            cik = url.rsplit("CIK", 1)[1].removesuffix(".json")
            sub = SUBMISSIONS[cik]
            recent = {
                "accessionNumber": [r[0] for r in sub["rows"]],
                "primaryDocument": [r[1] for r in sub["rows"]],
                "reportDate": [r[2] for r in sub["rows"]],
            }
            return FakeResponse(
                {
                    "tickers": sub["tickers"],
                    "name": sub["name"],
                    "filings": {"recent": recent, "files": []},
                }
            )
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(s, "_get", fake_get)
    return s


def _found(src, start, end, forms=None, tickers=None):
    return {m.source_doc_id: m for m in src.discover(start, end, forms=forms, tickers=tickers)}


def test_parse_master_index_skips_header_and_handles_both_date_formats():
    text = _master(
        _row(320193, "Apple Inc.", "10-K", "20261123", "0000320193-26-000001"),
        "789019|MICROSOFT CORP|10-Q|2026-11-23|edgar/data/789019/0000789019-26-000004.txt",
    ).decode()
    entries = list(parse_master_index(text))
    assert [(e.cik, e.form, e.filing_date, e.accession) for e in entries] == [
        ("0000320193", "10-K", date(2026, 11, 23), "0000320193-26-000001"),
        ("0000789019", "10-Q", date(2026, 11, 23), "0000789019-26-000004"),
    ]


def test_quarters_and_index_file_names():
    assert list(_quarters(date(2026, 11, 1), date(2027, 4, 1))) == [(2026, 4), (2027, 1), (2027, 2)]
    assert _index_file_date("master.20261123.idx") == date(2026, 11, 23)
    assert _index_file_date("master.941003.idx") == date(1994, 10, 3)
    assert _index_file_date("form.20261123.idx") is None


def test_all_companies_in_range_with_requested_forms(src):
    found = _found(src, date(2026, 11, 20), date(2026, 11, 23), forms=["10-K", "10-Q"])
    assert sorted(found) == [
        "0000320193-26-000001",  # AAPL 10-K (10-K/A and 8-K are other forms)
        "0000789019-26-000004",  # MSFT 10-Q
        "0001234567-26-000005",  # company with no ticker
    ]
    aapl = found["0000320193-26-000001"]
    assert (aapl.ticker, aapl.company_name, aapl.filing_date, aapl.period_of_report) == (
        "AAPL",
        "Apple Inc.",
        date(2026, 11, 20),
        date(2026, 9, 27),
    )
    assert aapl.url == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019326000001/aapl-10k.htm"
    )
    assert found["0001234567-26-000005"].ticker is None


def test_date_range_is_inclusive_and_spans_quarters(src):
    found = _found(src, date(2026, 11, 23), date(2027, 1, 4), forms=["10-Q"])
    assert sorted(found) == ["0000320193-27-000006", "0000789019-26-000004"]


def test_ticker_filter(src):
    found = _found(
        src, date(2026, 11, 20), date(2026, 11, 23), forms=["10-K", "8-K"], tickers=["msft"]
    )
    assert sorted(found) == ["0000789019-26-000002"]
    assert found["0000789019-26-000002"].ticker == "MSFT"


def test_only_filing_companies_are_looked_up(src):
    _found(src, date(2026, 11, 20), date(2026, 11, 20), forms=["10-K"])
    lookups = [u for u in src.requested if "/submissions/" in u]
    assert lookups == ["https://data.sec.gov/submissions/CIK0000320193.json"]


def test_days_outside_range_are_not_downloaded(src):
    _found(src, date(2026, 11, 23), date(2026, 11, 23))
    idx_files = [u for u in src.requested if u.endswith(".idx")]
    assert idx_files == [f"{DAILY}/2026/QTR4/master.20261123.idx"]


def test_unknown_ticker_and_bad_range(src):
    with pytest.raises(ValueError, match="Unknown ticker"):
        list(src.discover(date(2026, 11, 20), date(2026, 11, 23), tickers=["NOPE"]))
    with pytest.raises(ValueError):
        list(src.discover(date(2026, 11, 23), date(2026, 11, 20)))


def test_company_without_ticker_stored_under_cik(src, tmp_path, monkeypatch):
    from finrag_core.config import get_settings
    from finrag_core.schemas import RawDocument
    from finrag_core.storage.raw import get_sec_report_storage

    monkeypatch.setenv("DATASET_ROOT", str(tmp_path))
    get_settings.cache_clear()
    get_sec_report_storage.cache_clear()
    try:
        meta = _found(src, date(2026, 11, 23), date(2026, 11, 23), forms=["10-K"])[
            "0001234567-26-000005"
        ]
        _, path = src.store(RawDocument(metadata=meta, content=b"x"))
        assert path == (
            "10K_REPORT/2026/11/23/10k_report.20261123.CIK0001234567.0001234567-26-000005"
        )
    finally:
        get_settings.cache_clear()
        get_sec_report_storage.cache_clear()
