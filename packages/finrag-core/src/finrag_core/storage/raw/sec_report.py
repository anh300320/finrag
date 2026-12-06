import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from finrag_core.config import get_settings
from finrag_core.storage.raw.store import DatasetStorage, RawDataFile


def sec_dataset_name(report_type: str) -> str:
    """ "10-K" / "10K" / "10k" -> "10K_REPORT"."""
    return re.sub(r"[^A-Za-z0-9]", "", report_type).upper() + "_REPORT"


class SecReportFile(RawDataFile):
    """One SEC filing, named "10k_report.20261123.AAPL"."""

    def __init__(self, ts: datetime, ticker: str, report_type: str, content: bytes):
        super().__init__(ts)
        cleaned = re.sub(r"[^A-Za-z0-9_\-]+", "-", ticker).strip("-")
        if not cleaned:
            raise ValueError(f"Invalid ticker: {ticker!r}")
        self._ticker = cleaned.upper()
        self._report_type = report_type
        self._content = content

    @property
    def ticker(self) -> str:
        return self._ticker

    @property
    def report_type(self) -> str:
        return self._report_type

    @property
    def dataset(self) -> str:
        return sec_dataset_name(self._report_type)

    def content(self) -> bytes:
        return self._content

    def filename(self) -> str:
        return f"{self.dataset.lower()}.{self.ts:%Y%m%d}.{self._ticker}"


class SecReportStorage(DatasetStorage):
    """One dataset per report type:

        DATASET_ROOT/10K_REPORT/2026/11/23/10k_report.20261123.AAPL

    One file per ticker and day: a second filing on the same day overwrites
    the first. Only the date part of `ts` is kept in the file name.
    """

    def __init__(self, root: str | Path, report_type: str):
        super().__init__(root)
        self._report_type = report_type

    @property
    def dataset(self) -> str:
        return sec_dataset_name(self._report_type)

    def _resolve_path(self, data_file: RawDataFile) -> Path:
        if not isinstance(data_file, SecReportFile):
            raise TypeError(f"Expected SecReportFile, got {type(data_file).__name__}")
        if data_file.dataset != self.dataset:
            raise ValueError(f"{data_file.report_type} file can't be saved in {self.dataset}")
        return super()._resolve_path(data_file)  # <date dir>/<data_file.filename()>

    def _load(self, fp: Path, content: bytes) -> SecReportFile:
        _, day, ticker = fp.name.split(".")
        return SecReportFile(
            ts=datetime.strptime(day, "%Y%m%d"),
            ticker=ticker,
            report_type=self._report_type,
            content=content,
        )


@lru_cache
def get_sec_report_storage(report_type: str) -> SecReportStorage:
    return SecReportStorage(get_settings().dataset_root, report_type)
