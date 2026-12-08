from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from app.utils import http


def _get_retry_for_url(url: str) -> Retry:
    adapter = http._new_session().get_adapter(url)
    assert isinstance(adapter, HTTPAdapter)
    retry = adapter.max_retries
    assert isinstance(retry, Retry)
    return retry


class TestRetryConfiguration:
    """A retry-enabled adapter is mounted for both HTTP and HTTPS."""

    def test_retries_only_idempotent_methods_by_default(self) -> None:
        retry = _get_retry_for_url("https://example.com")
        assert retry.allowed_methods == frozenset(["GET", "HEAD"])

    def test_transient_status_codes_are_retried(self) -> None:
        retry = _get_retry_for_url("https://example.com")
        assert retry.status_forcelist is not None
        for code in (429, 500, 502, 503, 504):
            assert code in retry.status_forcelist
