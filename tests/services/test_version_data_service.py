import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.services.version_data_service import VersionDataService

SAMPLE_VERSIONS_DATA = {
    "win64": [
        {
            "manifest_id": "abc123",
            "version": "1.5.0",
            "status": "release",
            "dlcs": {"royalty": "def456", "ideology": "ghi789"},
        },
        {
            "manifest_id": "xyz789",
            "version": "1.4.0",
            "status": "release",
            "dlcs": {"royalty": "old123"},
        },
    ],
    "linux": [
        {
            "manifest_id": "lin001",
            "version": "1.5.0",
            "status": "release",
            "dlcs": {},
        },
    ],
}

SAMPLE_DEPOTS_DATA = {
    "base_game": {"win64": 294100, "linux": 294101},
    "royalty": {"win64": 294110},
}

SAMPLE_FULL_DATA = {
    "depots": SAMPLE_DEPOTS_DATA,
    "versions": SAMPLE_VERSIONS_DATA,
}


@pytest.fixture
def versions_json_file(tmp_path: Path) -> Path:
    path = tmp_path / "rimworld_versions.json"
    path.write_text(json.dumps(SAMPLE_FULL_DATA), encoding="utf-8")
    return path


def make_service(versions_path: Path) -> VersionDataService:
    """Helper to create a VersionDataService with a mock settings pointing to a given path."""
    mock_settings = MagicMock()
    mock_settings.external_rimworld_versions_file_path = str(versions_path)
    with patch(
        "app.services.version_data_service.Settings", return_value=mock_settings
    ):
        return VersionDataService()


class TestVersionDataServiceInit:
    def test_handles_invalid_json_gracefully(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.json"
        bad.write_text("{invalid json", encoding="utf-8")
        service = make_service(bad)
        assert service._versions_data == {}
        assert service._depots_data == {}


class TestGetAvailableVersions:
    def test_returns_newest_first(self, versions_json_file: Path) -> None:
        service = make_service(versions_json_file)
        versions = service.get_available_versions("win64")
        assert versions[0].version_string == "1.5.0"
        assert versions[1].version_string == "1.4.0"

    def test_includes_dlc_data(self, versions_json_file: Path) -> None:
        service = make_service(versions_json_file)
        versions = service.get_available_versions("win64")
        assert versions[0].dlcs == {"royalty": "def456", "ideology": "ghi789"}


class TestGetDepotId:
    def test_returns_depot_id_for_valid_item_and_platform(
        self, versions_json_file: Path
    ) -> None:
        service = make_service(versions_json_file)
        assert service.get_depot_id("base_game", "win64") == 294100
