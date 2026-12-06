from datetime import date, datetime
from pathlib import Path

import pytest
from finrag_core.storage.raw import DatasetStorage, RawDataFile, SecReportFile, SecReportStorage

TS = datetime(2026, 11, 23, 16, 30)


@pytest.fixture
def storage(tmp_path) -> SecReportStorage:
    return SecReportStorage(tmp_path, "10-K")


def test_save_path_matches_layout(storage):
    path = storage.save(SecReportFile(ts=TS, ticker="aapl", report_type="10-K", content=b"raw"))
    assert storage.relative(path) == "10K_REPORT/2026/11/23/10k_report.20261123.AAPL"
    assert path.read_bytes() == b"raw"


def test_report_type_spellings_map_to_same_dataset(tmp_path):
    for rt in ["10-K", "10K", "10k"]:
        assert SecReportStorage(tmp_path, rt).dataset == "10K_REPORT"


def test_load_for_date_returns_only_that_day(storage):
    storage.save(SecReportFile(ts=TS, ticker="AAPL", report_type="10-K", content=b"a"))
    storage.save(SecReportFile(ts=TS, ticker="MSFT", report_type="10-K", content=b"m"))
    storage.save(
        SecReportFile(ts=datetime(2026, 11, 2), ticker="NVDA", report_type="10-K", content=b"n")
    )
    (storage.dataset_dir / "2026/11/23/.10k_report.20261123.X.tmp").write_bytes(b"partial")

    files = list(storage.load_for_date(date(2026, 11, 23)))
    assert [(f.ticker, f.ts, f.content()) for f in files] == [
        ("AAPL", datetime(2026, 11, 23), b"a"),
        ("MSFT", datetime(2026, 11, 23), b"m"),
    ]


def test_load_for_date_with_no_data(storage):
    assert list(storage.load_for_date(date(2020, 1, 1))) == []


def test_resave_same_day_overwrites(storage):
    storage.save(SecReportFile(ts=TS, ticker="AAPL", report_type="10-K", content=b"v1"))
    storage.save(SecReportFile(ts=TS, ticker="AAPL", report_type="10-K", content=b"v2"))
    [f] = storage.load_for_date(TS.date())
    assert f.content() == b"v2"


def test_unsafe_ticker_is_sanitized(storage):
    path = storage.save(SecReportFile(ts=TS, ticker="../BRK.B", report_type="10-K", content=b"x"))
    assert path.name == "10k_report.20261123.BRK-B"


def test_rejects_path_outside_dataset(tmp_path):
    class Bad(DatasetStorage):
        dataset = "X"

        def _resolve_path(self, data_file: RawDataFile) -> Path:
            return self.root / "outside"

        def _load(self, fp, content):
            raise AssertionError

    with pytest.raises(ValueError):
        Bad(tmp_path).save(SecReportFile(ts=TS, ticker="A", report_type="10-K", content=b"x"))


def test_filename_comes_from_file():
    f = SecReportFile(ts=TS, ticker="AAPL", report_type="10-Q", content=b"x")
    assert f.filename() == "10q_report.20261123.AAPL"


def test_rejects_file_from_other_report_type(storage):
    with pytest.raises(ValueError):
        storage.save(SecReportFile(ts=TS, ticker="AAPL", report_type="10-Q", content=b"x"))
