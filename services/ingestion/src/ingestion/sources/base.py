import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Any

import httpx
from finrag_core.schemas import DocumentMetadata, RawDocument
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential


def _is_retryable(exc: BaseException) -> bool:
    """Retry network errors, 429 (rate limited) and 5xx. Other 4xx (404, 403, ...)
    won't succeed on a retry, so fail fast instead of spending more requests."""
    if isinstance(exc, httpx.TransportError):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code == 429 or code >= 500
    return False


class RateLimiter:
    """Simple token-interval limiter (thread-safe)."""

    def __init__(self, max_per_second: float):
        self.min_interval = 1.0 / max_per_second
        self._last = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            delta = time.monotonic() - self._last
            if delta < self.min_interval:
                time.sleep(self.min_interval - delta)
            self._last = time.monotonic()


class BaseSource(ABC):
    """A document source.

    discover()     -> metadata for candidate docs (cheap, dedup before downloading)
    fetch(meta)    -> RawDocument with bytes
    store(raw)     -> save the bytes to raw-data storage
    download(meta) -> fetch + store
    """

    name: str

    def __init__(self, user_agent: str, max_rps: float = 5.0, timeout: float = 30.0):
        self.http = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=timeout,
            follow_redirects=True,
        )
        self.limiter = RateLimiter(max_rps)

    @retry(
        retry=retry_if_exception(_is_retryable),
        wait=wait_exponential(multiplier=1, min=1, max=30),
        stop=stop_after_attempt(4),
        reraise=True,
    )
    def _get(self, url: str) -> httpx.Response:
        self.limiter.wait()
        resp = self.http.get(url)
        resp.raise_for_status()
        return resp

    @abstractmethod
    def discover(self, *args: Any, **kwargs: Any) -> Iterator[DocumentMetadata]:
        """Metadata of the documents to fetch; each source defines its own filters."""

    @abstractmethod
    def fetch(self, meta: DocumentMetadata) -> RawDocument: ...

    @abstractmethod
    def store(self, raw: RawDocument) -> tuple[str, str]:
        """Save to raw-data storage; return (dataset, path relative to DATASET_ROOT)."""

    def download(self, meta: DocumentMetadata) -> tuple[RawDocument, str, str]:
        raw = self.fetch(meta)
        dataset, path = self.store(raw)
        return raw, dataset, path

    def close(self) -> None:
        self.http.close()
