"""Tests for app.utils.mod_utils — mod utility functions."""

from collections.abc import Generator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.models.metadata.metadata_structure import (
    ListedMod,
    ModType,
    SteamDbEntry,
    SteamDbSchema,
)
from app.utils.mod_utils import (
    filter_eligible_mods_for_update,
    get_mod_name_from_pfid,
    is_recently_updated,
    resolve_workshop_updated_timestamp,
)


def _make_listed_mod(
    name: str = "Test Mod",
    mod_path: str | None = None,
    mod_type: ModType = ModType.STEAM_WORKSHOP,
    pfid: str | None = "12345",
) -> ListedMod:
    """Helper to build a ListedMod for testing."""
    mod = ListedMod(name=name, _mod_type=mod_type)
    if mod_path is not None:
        object.__setattr__(mod, "_mod_path", Path(mod_path))
    if pfid is not None:
        # Override the cached property
        mod.__dict__["published_file_id"] = pfid
    return mod


@pytest.fixture
def metadata_controller_mock() -> Generator[MagicMock]:
    with patch("app.utils.mod_utils.MetadataController.instance") as mock_instance:
        mock = MagicMock()
        p1 = str(Path("/path/to/mod1"))
        p2 = str(Path("/path/to/mod2"))
        mod1 = _make_listed_mod(name="Mod One", mod_path=p1, pfid="123")
        mod2 = _make_listed_mod(name="Mod Two", mod_path=p2, pfid="456")
        mock.mods_metadata = {
            p1: mod1,
            p2: mod2,
        }
        # Set up steam_db mock
        steam_db = MagicMock(spec=SteamDbSchema)
        entry = SteamDbEntry(steamName="External Mod", name="External Mod")
        steam_db.database = {"789": entry}
        mock.steam_db = steam_db
        mock_instance.return_value = mock
        yield mock


def test_get_mod_name_from_pfid_valid_internal(
    metadata_controller_mock: MagicMock,
) -> None:
    assert get_mod_name_from_pfid("123") == "Mod One"
    assert get_mod_name_from_pfid(123) == "Mod One"


# --- filter_eligible_mods_for_update tests ---


def _make_update_mod(
    name: str = "Test Mod",
    pfid: str = "12345",
    mod_type: ModType = ModType.STEAM_WORKSHOP,
    mod_path: str = "/mods/test",
) -> ListedMod:
    """Helper to build a ListedMod for update eligibility testing."""
    mod = _make_listed_mod(name=name, mod_path=mod_path, mod_type=mod_type, pfid=pfid)
    return mod


class TestFilterEligibleModsForUpdate:
    """Tests for filter_eligible_mods_for_update."""

    @pytest.fixture(autouse=True)
    def _mock_controller(self) -> Generator[None]:
        """Mock MetadataController.instance() for all tests."""
        with patch("app.utils.mod_utils.MetadataController.instance") as mock_instance:
            mock = MagicMock()
            # Default: no aux DB entries
            mock.get_metadata_with_path.return_value = (None, None)
            mock_instance.return_value = mock
            self.mock_controller = mock
            yield

    def _setup_aux_timestamps(
        self,
        path: str,
        acf_time_updated: int = -1,
        external_time_updated: int = -1,
        acf_time_touched: int = -1,
    ) -> None:
        """Configure aux DB mock to return timestamps for a given path."""
        aux_entry = MagicMock()
        aux_entry.acf_time_updated = acf_time_updated
        aux_entry.external_time_updated = external_time_updated
        aux_entry.acf_time_touched = acf_time_touched
        self.mock_controller.get_metadata_with_path.side_effect = lambda p: (
            (MagicMock(), aux_entry) if p == path else (None, None)
        )

    def test_basic_eligible_mod(self) -> None:
        """A workshop mod where external > internal_time_touched is eligible."""
        mod = _make_update_mod(mod_path="/mods/test1")
        # Set internal time via mocked path mtime
        with (
            patch("os.path.exists", return_value=True),
            patch("os.path.getmtime", return_value=1000.0),
        ):
            self._setup_aux_timestamps("/mods/test1", external_time_updated=2000)
            result = filter_eligible_mods_for_update({"/mods/test1": mod})
        assert len(result) == 1
        assert result[0]["name"] == "Test Mod"

    def test_internal_time_touched_preferred_over_acf_fallback(self) -> None:
        """When file mtime is more recent than acf_time_updated, it is used."""
        mod = _make_update_mod(mod_path="/mods/test2")
        # internal_time_touched=3000 > external=2000 => not eligible
        # acf_time_updated=1000 < external=2000 => would be eligible if used
        # max(3000, 1000) = 3000, so uses file mtime
        with (
            patch("os.path.exists", return_value=True),
            patch("os.path.getmtime", return_value=3000.0),
        ):
            self._setup_aux_timestamps(
                "/mods/test2",
                acf_time_updated=1000,
                external_time_updated=2000,
            )
            result = filter_eligible_mods_for_update({"/mods/test2": mod})
        assert len(result) == 0, (
            "Should use the more recent of internal_time_touched and acf_time_updated"
        )

    def test_acf_time_updated_preferred_when_more_recent_than_file_mtime(
        self,
    ) -> None:
        """acf_time_updated is used when it is more recent than file mtime."""
        mod = _make_update_mod(mod_path="/mods/test3")
        # internal_time_touched=1000 < external=2000 => would be eligible
        # acf_time_updated=3000 > external=2000 => not eligible (up-to-date)
        # max(1000, 3000) = 3000, so uses acf_time_updated
        with (
            patch("os.path.exists", return_value=True),
            patch("os.path.getmtime", return_value=1000.0),
        ):
            self._setup_aux_timestamps(
                "/mods/test3",
                acf_time_updated=3000,
                external_time_updated=2000,
            )
            result = filter_eligible_mods_for_update({"/mods/test3": mod})
        assert len(result) == 0, (
            "Should use acf_time_updated when it is more recent than file mtime"
        )

    def test_up_to_date_mod_skipped(self) -> None:
        """Mods where external <= internal are skipped."""
        mod1 = _make_update_mod(name="Equal", pfid="111", mod_path="/mods/eq")
        mod2 = _make_update_mod(name="Older External", pfid="222", mod_path="/mods/old")
        with (
            patch("os.path.exists", return_value=True),
            patch(
                "os.path.getmtime",
                side_effect=lambda p: 2000.0 if p == Path("/mods/eq") else 3000.0,
            ),
        ):
            self._setup_aux_timestamps("/mods/eq", external_time_updated=2000)
            # For multi-path mocking, chain side_effect
            aux_eq = MagicMock()
            aux_eq.acf_time_updated = -1
            aux_eq.external_time_updated = 2000
            aux_eq.acf_time_touched = -1
            aux_old = MagicMock()
            aux_old.acf_time_updated = -1
            aux_old.external_time_updated = 1000
            aux_old.acf_time_touched = -1

            def multi_aux(p: str) -> tuple[MagicMock | None, MagicMock | None]:
                if p == "/mods/eq":
                    return (MagicMock(), aux_eq)
                if p == "/mods/old":
                    return (MagicMock(), aux_old)
                return (None, None)

            self.mock_controller.get_metadata_with_path.side_effect = multi_aux
            result = filter_eligible_mods_for_update(
                {
                    "/mods/eq": mod1,
                    "/mods/old": mod2,
                }
            )
        assert len(result) == 0


class TestResolveWorkshopUpdatedTimestamp:
    """Tests for resolve_workshop_updated_timestamp (ACF preferred, external fallback)."""

    def _entry(self, acf: int, external: int) -> MagicMock:
        entry = MagicMock()
        entry.acf_time_updated = acf
        entry.external_time_updated = external
        return entry

    def test_acf_preferred_over_external(self) -> None:
        # Even when external is newer, the installed-content ACF time wins.
        assert resolve_workshop_updated_timestamp(self._entry(1000, 2000)) == 1000

    def test_falls_back_to_external_when_acf_zero(self) -> None:
        assert resolve_workshop_updated_timestamp(self._entry(0, 2000)) == 2000


class TestIsRecentlyUpdated:
    """Tests for is_recently_updated using an explicit `now` for determinism."""

    NOW = 1_000_000.0  # fixed reference time
    DAY = 86400

    def test_inside_window(self) -> None:
        ts = int(self.NOW - 1 * self.DAY)
        assert is_recently_updated(ts, 3, now=self.NOW) is True

    def test_outside_window(self) -> None:
        ts = int(self.NOW - 5 * self.DAY)
        assert is_recently_updated(ts, 3, now=self.NOW) is False
