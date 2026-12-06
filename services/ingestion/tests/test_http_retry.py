"""BaseSource._get retries only errors a retry can fix."""

import httpx
import pytest
from ingestion.sources.base import BaseSource
from ingestion.sources.sec_edgar import SecEdgarSource
from tenacity import wait_none


def _src(statuses: list[int]) -> tuple[SecEdgarSource, list[int]]:
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(statuses[min(len(calls), len(statuses)) - 1])

    s = SecEdgarSource("FinRAG test test@example.com")
    s.http = httpx.Client(transport=httpx.MockTransport(handler))
    return s, calls


def _get(src, url="https://example.com/x"):
    return BaseSource._get.retry_with(wait=wait_none())(src, url)


@pytest.mark.parametrize("status", [403, 404])
def test_client_errors_fail_without_retry(status):
    src, calls = _src([status])
    with pytest.raises(httpx.HTTPStatusError):
        _get(src)
    assert len(calls) == 1


@pytest.mark.parametrize("status", [429, 500, 503])
def test_rate_limit_and_server_errors_are_retried(status):
    src, calls = _src([status, status, 200])
    assert _get(src).status_code == 200
    assert len(calls) == 3


def test_gives_up_after_4_attempts():
    src, calls = _src([503])
    with pytest.raises(httpx.HTTPStatusError):
        _get(src)
    assert len(calls) == 4
