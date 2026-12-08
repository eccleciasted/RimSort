import json
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from github import GithubException
from sqlalchemy.orm import Session

from app.utils.github.models import GitHubReleaseCache
from app.utils.github.provider import (
    GitHubProvider,
    GitHubRateLimitError,
    ReleaseAsset,
    ReleaseInfo,
    parse_github_url,
)


class TestParseGitHubUrl:
    def test_url_with_trailing_path(self) -> None:
        assert parse_github_url("https://github.com/owner/repo/tree/main") == (
            "owner",
            "repo",
        )


class TestReleaseInfo:
    def test_filter_zip_assets(self) -> None:
        assets = [
            ReleaseAsset(
                name="Mod.zip", download_url="https://example.com/Mod.zip", size=1000
            ),
            ReleaseAsset(
                name="Mod.7z", download_url="https://example.com/Mod.7z", size=900
            ),
            ReleaseAsset(
                name="Source code (zip)",
                download_url="https://example.com/src.zip",
                size=500,
            ),
        ]
        release = ReleaseInfo(
            tag="v1.0.0",
            name="Release 1.0",
            published_at=datetime.now(tz=UTC),
            prerelease=False,
            assets=assets,
            body="Release notes here",
        )
        custom_zips = release.get_custom_zip_assets()
        assert len(custom_zips) == 1
        assert custom_zips[0].name == "Mod.zip"


class TestGitHubProvider:
    def test_get_latest_stable_release(self, cache_session: Session) -> None:
        now = datetime.now(tz=UTC)
        releases_data = [
            {
                "tag": "v2.0.0-beta",
                "name": "Beta 2.0",
                "published_at": (now + timedelta(days=1)).isoformat(),
                "prerelease": True,
                "assets": [],
                "body": "",
            },
            {
                "tag": "v1.0.0",
                "name": "Release 1.0",
                "published_at": now.isoformat(),
                "prerelease": False,
                "assets": [],
                "body": "",
            },
        ]
        cached = GitHubReleaseCache(
            owner_repo="author/Mod",
            releases_json=json.dumps(releases_data),
            last_checked=now,
        )
        cache_session.add(cached)
        cache_session.commit()

        provider = GitHubProvider(cache_session=cache_session)
        releases = provider.get_releases("author/Mod", check_interval_hours=24)
        latest = provider.get_latest_stable_release(releases)
        assert latest is not None
        assert latest.tag == "v1.0.0"


class TestFetchReleasesFromApi:
    """Tests for GitHubProvider._fetch_releases_from_api with mocked PyGitHub."""

    @patch("github.Github")
    def test_rate_limit_raises_error(self, mock_github_cls: MagicMock) -> None:
        mock_github_cls.return_value.get_repo.side_effect = GithubException(
            403, {"message": "rate limit"}, None
        )

        provider = GitHubProvider()
        with pytest.raises(GitHubRateLimitError):
            provider.get_releases("author/Mod", force_refresh=True)

    @patch("github.Github")
    def test_404_returns_empty_list(self, mock_github_cls: MagicMock) -> None:
        mock_github_cls.return_value.get_repo.side_effect = GithubException(
            404, {"message": "not found"}, None
        )

        provider = GitHubProvider()
        releases = provider.get_releases("author/Mod", force_refresh=True)
        assert releases == []
