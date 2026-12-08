import json
import shutil
from collections.abc import Generator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.controllers.metadata_controller import MetadataController
from app.controllers.metadata_db_controller import AuxMetadataController
from app.models.game_setup import GameSetup
from app.models.metadata.metadata_structure import (
    AboutXmlMod,
    CaseInsensitiveStr,
    ModType,
)
from app.models.settings import Settings
from app.utils.app_info import AppInfo
from app.utils.steam.steamcmd.wrapper import SteamcmdInterface
from app.views import dialogue
from tests.game_layout_fixtures import make_mods_config


@pytest.fixture
def mock_settings() -> Generator[MagicMock]:
    with (
        patch("app.models.settings.Settings.load") as _,
        patch("app.models.settings.Settings.save") as _,
    ):
        mock_settings = MagicMock(spec=Settings)
        mock_settings.load.return_value = None
        mock_settings.save.return_value = None

        mock_settings.external_community_rules_file_path = ""
        mock_settings.external_community_rules_metadata_source = "Disabled"
        mock_settings.external_community_rules_repo = ""
        mock_settings.external_steam_metadata_file_path = ""
        mock_settings.external_steam_metadata_source = "Disabled"
        mock_settings.external_steam_metadata_repo = ""
        mock_settings.external_no_version_warning_file_path = ""
        mock_settings.external_no_version_warning_metadata_source = "Disabled"
        mock_settings.external_no_version_warning_repo_path = ""
        mock_settings.external_use_this_instead_file_path = ""
        mock_settings.external_use_this_instead_metadata_source = "Disabled"
        mock_settings.external_use_this_instead_repo_path = ""
        mock_settings.prefer_versioned_about_tags = True
        mock_settings.database_expiry = 0
        mock_settings.case_insensitive_about_xml_lookup = True

        yield mock_settings


@pytest.fixture()
def mock_active_instance() -> MagicMock:
    instance = MagicMock(spec=GameSetup)
    instance.game_folder = ""
    instance.local_folder = ""
    instance.workshop_folder = ""
    return instance


@pytest.fixture()
def temp_db(tmp_path: Path) -> Generator[AuxMetadataController]:
    db_path = tmp_path / "test_metadata.db"
    controller = AuxMetadataController(db_path)
    yield controller


@pytest.fixture()
def metadata_controller(
    mock_settings: Settings,
    mock_active_instance: MagicMock,
    temp_db: AuxMetadataController,
) -> MetadataController:
    with (
        patch.object(SteamcmdInterface, "instance") as steamcmd_instance,
        patch.object(AppInfo, "user_rules_file", Path("tests/data/dbs/userRules.json")),
    ):
        steamcmd_instance.return_value = MagicMock(spec=SteamcmdInterface)
        steamcmd_instance.return_value.steamcmd_appworkshop_acf_path = str(
            Path("tests/data/instance/instance_1/steam")
            / "steamapps"
            / "workshop"
            / "appworkshop_294100.acf"
        )
        mock_settings.game = mock_active_instance
        db_path = Path(str(temp_db.engine.url.database))
        mock_settings.aux_db_path = db_path  # type: ignore[misc]
        AuxMetadataController._instances[db_path] = temp_db
        return MetadataController(mock_settings)


@pytest.fixture
def metadata_controller_p(
    metadata_controller: MetadataController,
    mock_active_instance: MagicMock,
) -> MetadataController:
    metadata_controller.settings.external_steam_metadata_file_path = (
        "tests/data/dbs/steamDB.json"
    )
    mock_active_instance.game_folder = "tests/data/mod_examples/RimWorld"
    mock_active_instance.local_folder = "tests/data/mod_examples/Local"
    mock_active_instance.workshop_folder = "tests/data/mod_examples/Steam"

    metadata_controller.reset_paths()
    return metadata_controller


def test_metadata_controller_refresh(metadata_controller_p: MetadataController) -> None:
    metadata_controller_p.refresh_metadata()

    assert metadata_controller_p.metadata_mediator.mods_metadata is not None
    assert len(metadata_controller_p.metadata_mediator.mods_metadata) > 0


@pytest.fixture
def metadata_controller_with_steamdb(
    metadata_controller_p: MetadataController,
) -> MetadataController:
    """metadata_controller_p with Steam DB source enabled."""
    metadata_controller_p.settings.external_steam_metadata_source = (
        "Configured file path"
    )
    metadata_controller_p.reset_paths()
    return metadata_controller_p


def test_steamdb_packageid_to_name_uses_packageid_not_pfid(
    metadata_controller_with_steamdb: MetadataController,
) -> None:
    """Verify mapping keys are actual packageIds, not published file IDs."""
    metadata_controller_with_steamdb.refresh_metadata()
    mapping = metadata_controller_with_steamdb.steamdb_packageid_to_name
    # The test steamDB.json has entries with packageId like "packageId1",
    # NOT keyed by the dict keys like "basic_mod1-multiversion-..."
    assert "packageid1" in mapping
    assert "basic_mod1-multiversion-multiauthor-nodependencies" not in mapping


def test_packageid_to_paths_invalidated_on_refresh(
    metadata_controller_p: MetadataController,
) -> None:
    """Verify cache is invalidated after refresh_metadata()."""
    metadata_controller_p.refresh_metadata()
    result1 = metadata_controller_p.packageid_to_paths
    metadata_controller_p.refresh_metadata()
    result2 = metadata_controller_p.packageid_to_paths
    assert result1 is not result2


# ---- Task 1: Path-based lookup helpers ----


# ---- Task 2: DB path properties ----


# ---- Task 3: steamcmd_acf_path property ----


# ---- Task 4: set_steam_db_blacklist mutation method ----


def test_set_steam_db_blacklist_persists_to_disk(
    metadata_controller_with_steamdb: MetadataController,
    tmp_path: Path,
) -> None:
    """Verify the JSON file written to disk is valid and contains the update."""
    mc = metadata_controller_with_steamdb
    mc.refresh_metadata()

    dest = tmp_path / "steamDB.json"
    shutil.copy(Path("tests/data/dbs/steamDB.json"), dest)
    mc.metadata_mediator.steam_db_path = dest

    pfid = "basic_mod4-multiversion-singleauthor-nodependencies"
    mc.set_steam_db_blacklist(pfid, blacklisted=True, comment="reason here")

    # Verify disk file is valid JSON with expected structure
    raw = json.loads(dest.read_text())
    assert "version" in raw
    assert "database" in raw
    assert isinstance(raw["version"], int)
    assert raw["version"] > 0

    # Verify the specific entry
    assert pfid in raw["database"]
    assert raw["database"][pfid]["blacklist"]["value"] is True
    assert raw["database"][pfid]["blacklist"]["comment"] == "reason here"

    # Verify version was updated with expiry offset
    # The version should be roughly time.time() + database_expiry
    import time

    expected_min = int(time.time()) - 10  # allow some slack
    assert raw["version"] >= expected_min


def test_process_update_refreshes_metadata(
    metadata_controller: MetadataController, tmp_path: Path
) -> None:
    """process_update should re-parse a mod and update mods_metadata."""
    mod_path = tmp_path / "test_mod"
    mod_path.mkdir()
    about_dir = mod_path / "About"
    about_dir.mkdir()
    (about_dir / "About.xml").write_text(
        "<ModMetaData><name>Original Name</name><packageId>test.mod</packageId></ModMetaData>"
    )

    metadata_controller.metadata_mediator.local_mods_path = tmp_path
    metadata_controller.metadata_mediator.game_path = tmp_path
    metadata_controller.metadata_mediator._game_version = "1.5"
    metadata_controller.metadata_mediator._mods_metadata = {}

    metadata_controller.process_creation("local", str(mod_path))
    assert metadata_controller.mods_metadata[str(mod_path)].name == "Original Name"

    (about_dir / "About.xml").write_text(
        "<ModMetaData><name>Updated Name</name><packageId>test.mod</packageId></ModMetaData>"
    )
    metadata_controller.process_update("local", str(mod_path))
    assert metadata_controller.mods_metadata[str(mod_path)].name == "Updated Name"


# ---- Task 4: get_mods_from_list ----


def _make_about_xml_mod(
    name: str,
    package_id: str,
    mod_type: ModType,
    mod_path: str | None = None,
) -> AboutXmlMod:
    """Helper to create an AboutXmlMod with the given properties.

    mod_type setter is write-once (from UNKNOWN), so we set it immediately.
    mod_path setter is also write-once; we bypass it via _mod_path to avoid
    side-effects on published_file_id cached_property.
    """
    mod = AboutXmlMod(name=name, package_id=CaseInsensitiveStr(package_id))
    mod.mod_type = mod_type
    if mod_path is not None:
        mod._mod_path = Path(mod_path)
    return mod


def test_get_mods_from_list_missing_mods(
    metadata_controller: MetadataController,
) -> None:
    """Package IDs not in metadata appear in the missing list."""
    mod_a = _make_about_xml_mod("Mod A", "author.moda", ModType.LOCAL, "/mods/mod_a")

    metadata_controller.metadata_mediator._mods_metadata = {
        "/mods/mod_a": mod_a,
    }

    active, _inactive, _duplicates, missing = metadata_controller.get_mods_from_list(
        ["author.modA", "nonexistent.mod"]
    )

    assert active == ["/mods/mod_a"]
    assert "nonexistent.mod" in missing
    assert len(missing) == 1


def test_get_mods_from_list_duplicate_resolution(
    metadata_controller: MetadataController,
) -> None:
    """When duplicate mods exist, resolve by source priority (default: Ludeon > Local > Workshop)."""
    # Same package ID, different sources
    mod_local = _make_about_xml_mod(
        "Core Local", "ludeon.rimworld", ModType.LOCAL, "/mods/local/core"
    )
    mod_ludeon = _make_about_xml_mod(
        "Core Ludeon", "ludeon.rimworld", ModType.LUDEON, "/mods/ludeon/core"
    )
    mod_workshop = _make_about_xml_mod(
        "Core Workshop",
        "ludeon.rimworld",
        ModType.STEAM_WORKSHOP,
        "/mods/workshop/core",
    )

    metadata_controller.metadata_mediator._mods_metadata = {
        "/mods/local/core": mod_local,
        "/mods/ludeon/core": mod_ludeon,
        "/mods/workshop/core": mod_workshop,
    }

    active, inactive, duplicates, missing = metadata_controller.get_mods_from_list(
        ["Ludeon.RimWorld"]
    )

    # Should pick Ludeon source (highest priority in default order)
    assert active == ["/mods/ludeon/core"]
    assert "/mods/local/core" in inactive
    assert "/mods/workshop/core" in inactive
    assert "ludeon.rimworld" in duplicates
    assert len(duplicates["ludeon.rimworld"]) == 3
    assert missing == []


def test_get_mods_from_list_steam_suffix_priority(
    metadata_controller: MetadataController,
) -> None:
    """The _steam suffix triggers Steam Workshop priority for duplicate resolution."""
    mod_local = _make_about_xml_mod(
        "My Mod Local", "author.mymod", ModType.LOCAL, "/mods/local/mymod"
    )
    mod_workshop = _make_about_xml_mod(
        "My Mod Workshop",
        "author.mymod",
        ModType.STEAM_WORKSHOP,
        "/mods/workshop/mymod",
    )

    metadata_controller.metadata_mediator._mods_metadata = {
        "/mods/local/mymod": mod_local,
        "/mods/workshop/mymod": mod_workshop,
    }

    active, inactive, _duplicates, missing = metadata_controller.get_mods_from_list(
        ["author.mymod_steam"]
    )

    # _steam suffix => SOURCE_PRIORITY_STEAM: Workshop > Local
    assert active == ["/mods/workshop/mymod"]
    assert "/mods/local/mymod" in inactive
    assert missing == []


def test_get_mods_from_list_git_duplicate_prefers_git_over_workshop(
    metadata_controller: MetadataController,
) -> None:
    """Regression test for issue #2300.

        For a bare package ID (no ``_steam`` suffix), a locally installed git-backed
        copy of a mod must win over a Steam Workshop copy that shares the package ID.
        If ``ModType.GIT`` is missing from the default source-priority order,
        resolution falls through to the Workshop copy and the in-development mod is
    # jscpd:ignore-start
        deactivated on reload.
    """
    mod_git = _make_about_xml_mod(
        "My Mod Git", "author.mymod", ModType.GIT, "/mods/local/mymod"
    )
    mod_workshop = _make_about_xml_mod(
        "My Mod Workshop",
        "author.mymod",
        ModType.STEAM_WORKSHOP,
        "/mods/workshop/mymod",
    )

    metadata_controller.metadata_mediator._mods_metadata = {
        "/mods/local/mymod": mod_git,
        "/mods/workshop/mymod": mod_workshop,
    }

    active, inactive, _duplicates, missing = metadata_controller.get_mods_from_list(
        ["author.mymod"]
        # jscpd:ignore-end
    )

    assert active == ["/mods/local/mymod"]
    assert "/mods/workshop/mymod" in inactive
    assert missing == []


def test_get_mods_from_list_steamcmd_duplicate_prefers_steamcmd_over_workshop(
    metadata_controller: MetadataController,
) -> None:
    """A SteamCMD copy must also win over a Workshop copy for a bare package ID.

    Like ``ModType.GIT``, ``ModType.STEAM_CMD`` must be selectable in the default
    source-priority order rather than falling through to Steam Workshop.
    """
    mod_steamcmd = _make_about_xml_mod(
        "My Mod SteamCMD", "author.mymod", ModType.STEAM_CMD, "/mods/local/mymod"
    )
    mod_workshop = _make_about_xml_mod(
        "My Mod Workshop",
        "author.mymod",
        ModType.STEAM_WORKSHOP,
        "/mods/workshop/mymod",
    )

    metadata_controller.metadata_mediator._mods_metadata = {
        "/mods/local/mymod": mod_steamcmd,
        "/mods/workshop/mymod": mod_workshop,
    }

    active, inactive, _duplicates, missing = metadata_controller.get_mods_from_list(
        ["author.mymod"]
    )

    assert active == ["/mods/local/mymod"]
    assert "/mods/workshop/mymod" in inactive
    assert missing == []


@pytest.mark.parametrize("exists", [False, True])
def test_live_config_empty_or_missing_does_not_write(
    metadata_controller: MetadataController, tmp_path: Path, exists: bool
) -> None:
    core = str(tmp_path / "Core")
    metadata_controller.metadata_mediator._mods_metadata = {
        core: _make_about_xml_mod("Core", "ludeon.rimworld", ModType.LUDEON, core)
    }
    config = tmp_path / "ModsConfig.xml"
    if exists:
        make_mods_config(config, [])
    original = config.read_bytes() if exists else None

    with (
        patch("app.utils.schema.show_warning") as import_warning,
        patch.object(dialogue, "show_warning") as config_warning,
    ):
        active, inactive, duplicates, missing = metadata_controller.get_mods_from_list(
            str(config)
        )

    assert config.exists() is exists
    if exists:
        assert config.read_bytes() == original
    assert (active, inactive) == (([], [core]) if exists else ([core], []))
    assert duplicates == {}
    assert missing == []
    import_warning.assert_not_called()
    config_warning.assert_not_called()


@pytest.mark.parametrize(
    "contents",
    [
        b"<savegame><meta><modIds><li>ludeon.rimworld</li></modIds></meta></savegame>",
        b"<ModsConfigData><activeMods><li>ludeon.rimworld</li></activeMods>",
    ],
)
def test_invalid_live_config_warns_without_loading_a_recoverable_prefix(
    metadata_controller: MetadataController, tmp_path: Path, contents: bytes
) -> None:
    config = tmp_path / "ModsConfig.xml"
    config.write_bytes(contents)
    core = str(tmp_path / "Core")
    metadata_controller.metadata_mediator._mods_metadata = {
        core: _make_about_xml_mod("Core", "ludeon.rimworld", ModType.LUDEON, core)
    }

    with (
        patch("app.utils.schema.show_warning"),
        patch.object(dialogue, "show_warning") as warning,
    ):
        result = metadata_controller.get_mods_from_list(str(config))

    assert result == ([], [core], {}, [])
    warning.assert_called_once()
    assert "ModsConfig.xml" in warning.call_args.kwargs["text"]
    assert config.read_bytes() == contents


# ---- Local mods path derivation ----


def test_reset_paths_derives_local_mods_from_game_when_empty(
    metadata_controller: MetadataController,
) -> None:
    """When local_folder is empty but game_folder is set, local_mods_path is derived as game_path / 'Mods'."""
    metadata_controller.settings.game.game_folder = "tests/data/mod_examples/RimWorld"
    metadata_controller.settings.game.local_folder = ""

    metadata_controller.reset_paths()

    assert metadata_controller.metadata_mediator.local_mods_path == Path(
        "tests/data/mod_examples/RimWorld/Mods"
    )
