import shutil
from pathlib import Path

import pygit2

from app.models.metadata.metadata_factory import (
    _create_scenario_mod_from_rsc,
    _parse_basic,
    create_base_rules,
    create_listed_mod_from_path,
    match_version,
    read_mods_config,
    read_rules_db,
    value_extractor,
)
from app.models.metadata.metadata_structure import (
    AboutXmlMod,
    CaseInsensitiveSet,
    ListedMod,
    ModType,
)
from app.utils.xml import xml_path_to_json

RIMWORLD_PATH = Path("tests/data/mod_examples/RimWorld")
LOCAL_MODS_PATH = Path("tests/data/mod_examples/Local")
STEAM_WORKSHOP_PATH = Path("tests/data/mod_examples/Steam")


def test_value_extractor_dict_li() -> None:
    # Test case: input is a dictionary with "li" key
    input_dict = {"li": ["apple", "banana", "cherry"]}
    assert value_extractor(input_dict) == input_dict["li"]

    input_dict = {"li": ["apple", "\nbanana", " cherry\n"]}
    assert value_extractor(input_dict) == ["apple", "banana", "cherry"]


def test__parse_required_ludeon_royalty() -> None:
    # Test parse required using data from data folder - Ludeon Royalty
    path = Path("tests/data/mod_examples/RimWorld/Data/Royalty/About/About.xml")
    mod_data = xml_path_to_json(str(path))["ModMetaData"]
    mod = _parse_basic(mod_data, AboutXmlMod())

    assert mod.package_id == "ludeon.rimworld.royalty"
    assert mod.name == "RimWorld - Royalty"
    assert mod.description == "DLC #1"
    assert mod.authors == ["Ludeon Studios"]
    assert mod.steam_app_id == 1149640
    assert mod.supported_versions == {"1.5"}
    assert mod.valid


def test__parse_steam_mod_1() -> None:
    # Test case: Steam mod 1
    path = Path("tests/data/mod_examples/Steam/steam_mod_1/About/About.xml")
    mod_data = xml_path_to_json(str(path))["ModMetaData"]
    mod = _parse_basic(mod_data, AboutXmlMod())

    assert mod.package_id == "steam.mod1"
    assert mod.name == "steam mod 1"
    assert mod.authors == ["steam mod 1 author"]
    assert mod.supported_versions == {"1.3", "1.4", "1.5"}
    assert mod.valid


def test_match_version_multiple_results_stop_at_first() -> None:
    # Test case: stop_at_first parameter is set to True
    input_dict = {"v1.2": "value1", "v1.3": "value2", "v1.3.1": "value3"}
    target_version = "1.3"
    assert match_version(input_dict, target_version, stop_at_first=True) == (
        True,
        "value2",
    )


def test_create_base_rules_ludeon_core() -> None:
    # Test case: Ludeon Core
    path = Path("tests/data/mod_examples/RimWorld/Data/Core/About/About.xml")
    mod_data = xml_path_to_json(str(path))["ModMetaData"]
    rules = create_base_rules(mod_data, "1.5")

    assert rules.dependencies == {}
    assert rules.load_before == CaseInsensitiveSet(
        {"ludeon.rimworld.ideology", "ludeon.rimworld.royalty"}
    )
    assert rules.load_after == CaseInsensitiveSet()


def test_create_scenario_mod_from_rsc_valid() -> None:
    path = Path("tests/data/mod_examples/Local/scenario_mod_1/scenario abc.rsc")

    valid, mod = _create_scenario_mod_from_rsc(path.parent, path)

    assert valid
    assert mod.valid

    assert mod.supported_versions == {"1.2.2900 rev837"}
    assert mod.name == "Name"
    assert mod.summary == "Summary"
    assert mod.description == "Description"


def test_create_listed_mod_from_path_local_mod_1() -> None:
    path = Path("tests/data/mod_examples/Local/local_mod_1")
    valid, mod = create_listed_mod_from_path(
        path, "1.5", LOCAL_MODS_PATH, RIMWORLD_PATH, STEAM_WORKSHOP_PATH
    )

    assert valid
    assert mod.valid
    assert mod.mod_type == ModType.LOCAL

    assert mod.description == "Description 1.5"
    assert mod.c_sharp_mod


def test_create_listed_mod_from_path_steamcmd_mod_1() -> None:
    path = Path("tests/data/mod_examples/Local/steamcmd_mod_1")
    valid, mod = create_listed_mod_from_path(
        path, "1.5", LOCAL_MODS_PATH, RIMWORLD_PATH, STEAM_WORKSHOP_PATH
    )

    assert valid
    assert mod.valid
    assert mod.mod_type == ModType.STEAM_CMD

    assert mod.description == "This is steamcmd mod 1 description"
    assert not mod.c_sharp_mod


def _create_git_mod_from_steamcmd_fixture(
    tmp_path: Path, directory_name: str
) -> tuple[bool, ListedMod]:
    local_mods_path = tmp_path / "Local"
    path = local_mods_path / directory_name
    shutil.copytree(
        Path("tests/data/mod_examples/Local/steamcmd_mod_1"),
        path,
    )
    _ = pygit2.init_repository(str(path), False)

    return create_listed_mod_from_path(
        path,
        "1.5",
        local_mods_path,
        tmp_path / "RimWorld",
        tmp_path / "Steam",
    )


def test_create_listed_mod_from_path_steamcmd_mod_with_git_repository(
    tmp_path: Path,
) -> None:
    valid, mod = _create_git_mod_from_steamcmd_fixture(tmp_path, "1111")

    assert valid
    assert mod.valid
    assert mod.mod_type == ModType.STEAM_CMD


def test_create_listed_mod_from_path_fishery(tmp_path: Path) -> None:
    path = Path("tests/data/mod_examples/Local/Fishery")
    # Copy entierty of path to temporary folder
    shutil.copytree(path, tmp_path / path)

    # Init temp git repo
    _ = pygit2.init_repository(str(tmp_path / path), False)

    path = tmp_path / path

    valid, mod = create_listed_mod_from_path(
        path,
        "1.5",
        tmp_path / LOCAL_MODS_PATH,
        tmp_path / RIMWORLD_PATH,
        tmp_path / STEAM_WORKSHOP_PATH,
    )
    assert valid
    assert mod.valid

    assert isinstance(mod, AboutXmlMod)
    assert mod.package_id == "bs.fishery"
    assert mod.name == "Fishery - Modding Library"
    assert mod.authors == ["bradson"]
    assert mod.supported_versions == {"1.2", "1.3", "1.4", "1.5"}
    assert mod.mod_type == ModType.GIT


def test_read_rules_db_invalid_json(tmp_path: Path) -> None:
    path = tmp_path / "rules.json"
    path.write_bytes(b"not json")
    assert read_rules_db(path) is None


def test_read_mod_config_invalid_1() -> None:
    path = Path("tests/data/modconfigs/invalid_1/ModConfig.xml")
    mods_config = read_mods_config(path)

    assert mods_config is None


def _create_mod_with_noncanonical_about_xml(tmp_path: Path) -> Path:
    """Create a mod directory with non-canonical casing (about/about.xml)."""
    mod_path = tmp_path / "case_mod"
    about_dir = mod_path / "about"
    about_dir.mkdir(parents=True)
    (about_dir / "about.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<ModMetaData>\n"
        "  <name>Case Test Mod</name>\n"
        "  <author>Test</author>\n"
        "  <packageId>test.casemod</packageId>\n"
        "  <supportedVersions><li>1.5</li></supportedVersions>\n"
        "  <description>desc</description>\n"
        "</ModMetaData>\n"
    )
    return mod_path


def test_create_listed_mod_case_insensitive_enabled(tmp_path: Path) -> None:
    """Mod with about/about.xml (wrong casing) loads when toggle is enabled."""
    mod_path = _create_mod_with_noncanonical_about_xml(tmp_path)

    valid, mod = create_listed_mod_from_path(
        mod_path,
        "1.5",
        LOCAL_MODS_PATH,
        RIMWORLD_PATH,
        STEAM_WORKSHOP_PATH,
        case_insensitive_about_xml=True,
    )
    assert valid
    assert mod.valid
