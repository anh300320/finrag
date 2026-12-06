"""Step 1: discover -> fetch -> save to raw storage -> record as "fetched"."""

import logging
from dataclasses import dataclass, field

from ingestion import records
from ingestion.sources.base import BaseSource

log = logging.getLogger(__name__)


@dataclass
class DownloadStats:
    discovered: int = 0
    skipped: int = 0
    downloaded: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)


def download_source(source: BaseSource, force: bool = False, **discover_kwargs) -> DownloadStats:
    stats = DownloadStats()
    for meta in source.discover(**discover_kwargs):
        stats.discovered += 1
        if not force and records.is_downloaded(meta):
            stats.skipped += 1
            log.info("skip %s (already downloaded)", meta.source_doc_id)
            continue
        try:
            raw, dataset, path = source.download(meta)
            records.save_downloaded(raw, dataset, path)
            stats.downloaded += 1
            log.info("downloaded %s -> %s", meta.title, path)
        except Exception as e:  # keep going; one bad filing shouldn't stop the batch
            stats.failed += 1
            stats.errors.append(f"{meta.source_doc_id}: {e!r}")
            log.exception("download failed %s", meta.source_doc_id)
    return stats
