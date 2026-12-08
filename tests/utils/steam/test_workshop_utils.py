"""Tests for check_if_pfids_blacklisted in workshop_utils."""

from unittest.mock import patch

from app.models.metadata.metadata_structure import SteamDbEntry, SteamDbEntryBlacklist
from app.utils.steam.workshop_utils import check_if_pfids_blacklisted

DIALOGUE_PATH = "app.utils.steam.workshop_utils.show_dialogue_conditional"


def _make_entry(
    *,
    blacklisted: bool = False,
    comment: str = "",
    name: str = "Test Mod",
) -> SteamDbEntry:
    return SteamDbEntry(
        steamName=name,
        blacklist=SteamDbEntryBlacklist(value=blacklisted, comment=comment),
    )


class TestCheckIfPfidsBlacklisted:
    def test_skip_removes_blacklisted(self) -> None:
        db = {
            "111": _make_entry(),
            "222": _make_entry(blacklisted=True, comment="malware"),
            "333": _make_entry(),
        }
        with patch(DIALOGUE_PATH, return_value="Skip blacklisted mods"):
            result = check_if_pfids_blacklisted(["111", "222", "333"], db)
        assert "222" not in result
        assert result == ["111", "333"]

    def test_download_keeps_blacklisted(self) -> None:
        db = {
            "111": _make_entry(),
            "222": _make_entry(blacklisted=True, comment="stolen"),
        }
        with patch(DIALOGUE_PATH, return_value="Download blacklisted mods"):
            result = check_if_pfids_blacklisted(["111", "222"], db)
        assert result == ["111", "222"]
