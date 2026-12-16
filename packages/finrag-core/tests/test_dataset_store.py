from datetime import date, datetime
from pathlib import Path

import pytest
from finrag_core.storage.raw import DatasetStorage, RawDataFile, SecReportFile, SecReportStorage

TS = datetime(2026, 11, 23, 16, 30)


def _file(ticker="AAPL", accession="acc-1", content=b"x", ts=TS, report_type="10-K"):
    return SecReportFile(
        ts=ts, ticker=ticker, accession=accession, report_type=report_type, content=content
    )


@pytest.fixture
def storage(tmp_path) -> SecReportStorage:
    return SecReportStorage(tmp_path, "10-K")


def test_save_path_matches_layout(storage):
    path = storage.save(_file(ticker="aapl", accession="0000320193-26-000123", content=b"raw"))
    assert (
        storage.relative(path)
        == "10K_REPORT/2026/11/23/10k_report.20261123.AAPL.0000320193-26-000123"
    )
    assert path.read_bytes() == b"raw"


def test_report_type_spellings_map_to_same_dataset(tmp_path):
    for rt in ["10-K", "10K", "10k"]:
        assert SecReportStorage(tmp_path, rt).dataset == "10K_REPORT"


def test_load_for_date_returns_only_that_day(storage):
    storage.save(_file(content=b"a"))
    storage.save(_file(ticker="MSFT", content=b"m"))
    storage.save(_file(ticker="NVDA", content=b"n", ts=datetime(2026, 11, 2)))
    (storage.dataset_dir / "2026/11/23/.10k_report.20261123.X.acc-9.tmp").write_bytes(b"partial")

    files = list(storage.load_for_date(date(2026, 11, 23)))
    assert [(f.ticker, f.accession, f.ts, f.content()) for f in files] == [
        ("AAPL", "acc-1", datetime(2026, 11, 23), b"a"),
        ("MSFT", "acc-1", datetime(2026, 11, 23), b"m"),
    ]


def test_load_for_date_with_no_data(storage):
    assert list(storage.load_for_date(date(2020, 1, 1))) == []


def test_resaving_same_filing_overwrites(storage):
    storage.save(_file(content=b"v1"))
    storage.save(_file(content=b"v2"))
    [f] = storage.load_for_date(TS.date())
    assert f.content() == b"v2"


def test_two_filings_same_ticker_same_day_both_kept(storage):
    storage.save(_file(content=b"1"))
    storage.save(_file(accession="acc-2", content=b"2"))
    files = list(storage.load_for_date(TS.date()))
    assert [(f.accession, f.content()) for f in files] == [("acc-1", b"1"), ("acc-2", b"2")]


def test_unsafe_accession_is_sanitized(storage):
    f = _file(accession="../x.y")
    assert storage.save(f).name == "10k_report.20261123.AAPL.x-y"


def test_unsafe_ticker_is_sanitized(storage):
    path = storage.save(_file(ticker="../BRK.B"))
    assert path.name == "10k_report.20261123.BRK-B.acc-1"


def test_rejects_path_outside_dataset(tmp_path):
    class Bad(DatasetStorage):
        @property
        def dataset(self) -> str:
            return "X"

        def _resolve_path(self, data_file: RawDataFile) -> Path:
            return self.root / "outside"

        def _load(self, fp, content):
            raise AssertionError

    with pytest.raises(ValueError):
        Bad(tmp_path).save(_file(ticker="A"))


def test_filename_comes_from_file():
    f = _file(report_type="10-Q")
    assert f.filename() == "10q_report.20261123.AAPL.acc-1"


def test_rejects_file_from_other_report_type(storage):
    with pytest.raises(ValueError):
        storage.save(_file(report_type="10-Q"))
