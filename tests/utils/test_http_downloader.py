import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.utils.http_downloader import (
    HTTP_CACHE_FILENAME,
    DownloadResult,
    HttpDatabaseDownloader,
)


def _create_fake_zip(
    tmp_path: Path, repo_name: str, branch: str, files: dict[str, str]
) -> bytes:
    """Create a zip archive mimicking GitHub's format: <repo>-<branch>/<files>."""
    zip_path = tmp_path / "test.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, content in files.items():
            zf.writestr(f"{repo_name}-{branch}/{name}", content)
    return zip_path.read_bytes()


def _make_200_response(
    zip_bytes: bytes,
    etag: str = '"new_etag"',
    last_modified: str = "Wed, 21 May 2026 10:00:00 GMT",
) -> MagicMock:
    """Build a mock response for a 200 with streaming zip content."""
    headers_dict = {
        "ETag": etag,
        "Last-Modified": last_modified,
        "Content-Length": str(len(zip_bytes)),
    }
    response = MagicMock()
    response.status_code = 200
    # Use a real dict — it already has .get() and [] access
    response.headers = headers_dict
    response.iter_content = MagicMock(return_value=[zip_bytes])
    response.raise_for_status = MagicMock()
    return response


def _make_304_response() -> MagicMock:
    """Build a mock response for a 304 Not Modified."""
    response = MagicMock()
    response.status_code = 304
    response.raise_for_status = MagicMock()
    return response


class TestHttpDatabaseDownloader304:
    """304 conditional response returns UP_TO_DATE."""

    @patch("app.utils.http_downloader.http.get")
    def test_returns_up_to_date_on_304(
        self, mock_get: MagicMock, tmp_path: Path
    ) -> None:
        mock_get.return_value = _make_304_response()

        # Pre-populate a repo dir with cache metadata so conditional headers are sent
        repo_dir = tmp_path / "TestRepo"
        repo_dir.mkdir()
        cache_file = repo_dir / HTTP_CACHE_FILENAME
        cache_file.write_text(
            json.dumps(
                {"etag": '"old_etag"', "last_modified": "Mon, 19 May 2026 08:00:00 GMT"}
            )
        )

        downloader = HttpDatabaseDownloader()
        result, error = downloader.download(
            "https://example.com/test.zip", tmp_path, "TestRepo"
        )

        assert result == DownloadResult.UP_TO_DATE
        assert error is None


class TestHttpDatabaseDownloader200:
    """200 response extracts zip and returns UPDATED."""

    @patch("app.utils.http_downloader.http.get")
    def test_extracts_zip_contents(self, mock_get: MagicMock, tmp_path: Path) -> None:
        zip_bytes = _create_fake_zip(
            tmp_path, "TestRepo", "main", {"data.json": '{"key": "value"}'}
        )
        mock_get.return_value = _make_200_response(zip_bytes)

        downloader = HttpDatabaseDownloader()
        downloader.download("https://example.com/test.zip", tmp_path, "TestRepo")

        extracted = tmp_path / "TestRepo" / "data.json"
        assert extracted.exists()
        assert json.loads(extracted.read_text()) == {"key": "value"}


class TestHttpDatabaseDownloaderFailure:
    """Network error returns FAILED and preserves existing files."""

    @patch("app.utils.http_downloader.http.get")
    def test_bad_zip_returns_failed_preserves_existing(
        self, mock_get: MagicMock, tmp_path: Path
    ) -> None:
        repo_dir = tmp_path / "TestRepo"
        repo_dir.mkdir()
        existing_file = repo_dir / "data.json"
        existing_file.write_text('{"existing": true}')

        response = MagicMock()
        response.status_code = 200
        response.headers = {"Content-Length": "10"}
        response.iter_content = MagicMock(return_value=[b"not a zip file"])
        response.raise_for_status = MagicMock()
        mock_get.return_value = response

        downloader = HttpDatabaseDownloader()
        result, error = downloader.download(
            "https://example.com/test.zip", tmp_path, "TestRepo"
        )

        assert result == DownloadResult.FAILED
        assert error is not None
        # Existing files must survive
        assert existing_file.exists()
        assert json.loads(existing_file.read_text()) == {"existing": True}
