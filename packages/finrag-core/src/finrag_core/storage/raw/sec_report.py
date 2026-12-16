import re
from abc import abstractmethod
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from finrag_core.config import get_settings
from finrag_core.storage.raw.store import DatasetStorage, RawDataFile


def sec_dataset_name(report_type: str, kind: str = "REPORT") -> str:
    """ "10-K" / "10K" / "10k" -> "10K_REPORT" (or "10K_PARSED" with kind="PARSED")."""
    return re.sub(r"[^A-Za-z0-9]", "", report_type).upper() + f"_{kind}"


def _name_part(value: str, what: str) -> str:
    """Make `value` safe as one dot-separated part of a file name."""
    cleaned = re.sub(r"[^A-Za-z0-9_\-]+", "-", value).strip("-")
    if not cleaned:
        raise ValueError(f"Invalid {what}: {value!r}")
    return cleaned


class SecReportFile(RawDataFile):
    """One SEC filing, named "10k_report.20261123.AAPL.0000320193-26-000123".

    The accession number (the SEC's filing id) makes the name unique: a company
    can file two reports of the same type on the same day.
    """

    def __init__(self, ts: datetime, ticker: str, accession: str, report_type: str, content: bytes):
        super().__init__(ts)
        self._ticker = _name_part(ticker, "ticker").upper()
        self._accession = _name_part(accession, "accession number")
        self._report_type = report_type
        self._content = content

    @property
    def ticker(self) -> str:
        return self._ticker

    @property
    def accession(self) -> str:
        return self._accession

    @property
    def report_type(self) -> str:
        return self._report_type

    @property
    def dataset(self) -> str:
        return sec_dataset_name(self._report_type)

    def content(self) -> bytes:
        return self._content

    def filename(self) -> str:
        return f"{self.dataset.lower()}.{self.ts:%Y%m%d}.{self._ticker}.{self._accession}"


class SecFilingStorage[S: SecReportFile](DatasetStorage[S]):
    """SEC filings of one report type, one file per filing:

        DATASET_ROOT/<FORM>_<KIND>/2026/11/23/<form>_<kind>.20261123.AAPL.0000320193-26-000123<suffix>

    Only the date part of `ts` is kept in the file name. Subclasses pick the kind
    ("REPORT", "PARSED"), the suffix and the file class.
    """

    kind = "REPORT"
    suffix = ""

    def __init__(self, root: str | Path, report_type: str):
        super().__init__(root)
        self._report_type = report_type

    @property
    def dataset(self) -> str:
        return sec_dataset_name(self._report_type, kind=self.kind)

    def _resolve_path(self, data_file: S) -> Path:
        if data_file.dataset != self.dataset:
            raise ValueError(f"{data_file.report_type} file can't be saved in {self.dataset}")
        return super()._resolve_path(data_file)  # <date dir>/<data_file.filename()>

    def _load(self, fp: Path, content: bytes) -> S:
        _, day, ticker, accession = fp.name.removesuffix(self.suffix).split(".")
        return self._new_file(datetime.strptime(day, "%Y%m%d"), ticker, accession, content)

    @abstractmethod
    def _new_file(self, ts: datetime, ticker: str, accession: str, content: bytes) -> S:
        """A file of this storage's class."""


class SecReportStorage(SecFilingStorage[SecReportFile]):
    """The filings as downloaded: DATASET_ROOT/10K_REPORT/..."""

    def _new_file(self, ts: datetime, ticker: str, accession: str, content: bytes):
        return SecReportFile(ts, ticker, accession, self._report_type, content)


@lru_cache
def get_sec_report_storage(report_type: str) -> SecReportStorage:
    return SecReportStorage(get_settings().dataset_root, report_type)
