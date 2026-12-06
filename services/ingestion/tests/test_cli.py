from datetime import date

import pytest
from ingestion import cli
from ingestion.pipeline import DownloadStats
from typer.testing import CliRunner


@pytest.fixture
def calls(monkeypatch):
    recorded = []

    class FakeSource:
        def __init__(self, *args):
            pass

        def resolve_cik(self, ticker):
            if ticker == "NOPE":
                raise ValueError("Unknown ticker: NOPE")
            return "0000000001", ticker

        def close(self):
            pass

    def fake_download_source(src, force, **kwargs):
        recorded.append(kwargs)
        return DownloadStats()

    monkeypatch.setattr(cli, "SecEdgarSource", FakeSource)
    monkeypatch.setattr(cli, "download_source", fake_download_source)
    return recorded


def _run(*args):
    return CliRunner().invoke(cli.app, ["download", *args])


def test_downloads_all_companies_for_the_range(calls):
    r = _run("--start-date", "2026-01-01", "--end-date", "2026-03-31", "-f", "10-K")
    assert r.exit_code == 0, r.output
    assert calls == [
        {
            "start_date": date(2026, 1, 1),
            "end_date": date(2026, 3, 31),
            "forms": ["10-K"],
            "tickers": None,
        }
    ]


def test_ticker_option_restricts_companies(calls):
    r = _run("--start-date", "2026-01-01", "--end-date", "2026-01-31", "-t", "nvda", "-t", "AAPL")
    assert r.exit_code == 0, r.output
    assert calls[0]["tickers"] == ["NVDA", "AAPL"]


@pytest.mark.parametrize(
    "args",
    [
        ["--start-date", "2026-01-01"],  # missing end
        ["--start-date", "2026-13-01", "--end-date", "2026-12-31"],  # bad date
        ["--start-date", "2026-02-01", "--end-date", "2026-01-01"],  # start after end
        ["--start-date", "2026-01-01", "--end-date", "2026-01-31", "-t", "NOPE"],  # unknown
    ],
)
def test_rejects_bad_input(calls, args):
    r = _run(*args)
    assert r.exit_code != 0
    assert calls == []
