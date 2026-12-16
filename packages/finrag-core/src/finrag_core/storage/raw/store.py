"""Raw data storage.

    DATASET_ROOT/<dataset>/<YYYY>/<MM>/<DD>/<file name>
    DATASET_ROOT/10K_REPORT/2026/11/23/10k_report.20261123.AAPL

Each dataset has a `DatasetStorage` subclass that decides the file name
(`_resolve_path`) and how to rebuild a file from disk (`_load`). The base class
handles the folders and the I/O.
"""

import os
from abc import ABC, abstractmethod
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path


class RawDataFile(ABC):
    def __init__(self, ts: datetime):
        self._ts = ts

    @property
    def ts(self) -> datetime:
        return self._ts

    @abstractmethod
    def content(self) -> bytes:
        """The raw bytes."""

    @abstractmethod
    def filename(self) -> str:
        raise NotImplementedError


class DatasetStorage[F: RawDataFile](ABC):
    """Storage for one kind of file, F: `load_for_date` gives back F objects."""

    def __init__(self, root: str | Path):
        self._root = Path(root).expanduser().resolve()

    @property
    def root(self) -> Path:
        return self._root

    @property
    @abstractmethod
    def dataset(self) -> str:
        """Folder under the root, e.g. "10K_REPORT"."""

    @property
    def dataset_dir(self) -> Path:
        return self._root / self.dataset

    @abstractmethod
    def _resolve_path(self, data_file: F) -> Path:
        """Full path for this file. Usually `self._resolve_date_dir(...) / <name>`."""
        return self._resolve_date_dir(data_file.ts) / data_file.filename()

    @abstractmethod
    def _load(self, fp: Path, content: bytes) -> F:
        """Rebuild a file from its path and bytes."""

    def save(self, data_file: F) -> Path:
        """Write the file atomically and return where it was written."""
        path = self._resolve_path(data_file).resolve()
        if not path.is_relative_to(self.dataset_dir):
            raise ValueError(f"{type(self).__name__} resolved outside {self.dataset_dir}: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_bytes(data_file.content())
        os.replace(tmp, path)  # atomic: readers never see a half-written file
        return path

    def load_for_date(self, trd_date: date) -> Iterator[F]:
        """Every file in this date's folder, in file-name order."""
        date_dir = self._resolve_date_dir(trd_date)
        if not date_dir.is_dir():
            return
        for fp in sorted(date_dir.iterdir()):
            if fp.is_file() and not fp.name.startswith("."):  # skip in-progress .tmp files
                yield self._load(fp, fp.read_bytes())

    def relative(self, path: Path) -> str:
        """Path relative to the root (what the DB stores)."""
        return path.relative_to(self._root).as_posix()

    def _resolve_date_dir(self, trd_date: date) -> Path:
        return self.dataset_dir / f"{trd_date:%Y}" / f"{trd_date:%m}" / f"{trd_date:%d}"
