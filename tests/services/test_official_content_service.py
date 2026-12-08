from pathlib import Path

import pytest

from app.models.metadata.metadata_factory import create_listed_mod_from_path
from app.models.metadata.metadata_structure import ListedMod, ModType
from app.services import official_content_service
from tests.game_layout_fixtures import GameInstall, make_game_install
from tests.game_layout_fixtures import make_mods_config as make_config


def discover_official_mods(install: GameInstall) -> dict[str, ListedMod]:
    mods: dict[str, ListedMod] = {}
    for path in install.data_path.iterdir():
        valid, mod = create_listed_mod_from_path(
            path, "1.7.4976", install.mods_path, install.content_root, None
        )
        assert valid
        mods[str(path)] = mod
    return mods


def test_missing_core_is_reported(tmp_path: Path) -> None:
    install = make_game_install(tmp_path / "RimWorld", "linux")
    config = make_config(tmp_path / "ModsConfig.xml", [])
    issues = official_content_service.find_official_content_issues(
        {}, install.launch_location, config
    )
    assert issues.missing_package_ids == ("ludeon.rimworld",)
    assert issues.has_issues
    assert issues.data_path == install.data_path
    assert not issues.config_unreadable


@pytest.mark.parametrize(
    "mod_type", [ModType.LOCAL, ModType.STEAM_WORKSHOP, ModType.LUDEON]
)
def test_impostor_outside_selected_data_cannot_satisfy_core(
    tmp_path: Path, mod_type: ModType
) -> None:
    install = make_game_install(tmp_path / "RimWorld", "linux")
    mods = discover_official_mods(install)
    core = mods[str(install.data_path / "Core")]
    core._mod_path = tmp_path / "Workshop" / "FakeCore"
    core._mod_type = mod_type
    config = make_config(tmp_path / "ModsConfig.xml", ["ludeon.rimworld"])
    issues = official_content_service.find_official_content_issues(
        mods, install.launch_location, config
    )
    assert issues.missing_package_ids == ("ludeon.rimworld",)


@pytest.mark.parametrize("dlcs", [(), ("Royalty",)])
def test_discovered_content_and_single_active_item_are_safe(
    tmp_path: Path, dlcs: tuple[str, ...]
) -> None:
    install = make_game_install(tmp_path / "RimWorld", "linux", dlcs=dlcs)
    config = make_config(tmp_path / "ModsConfig.xml", ["LUDEON.RIMWORLD"])
    issues = official_content_service.find_official_content_issues(
        discover_official_mods(install), install.launch_location, config
    )
    assert not issues.has_issues
