from pathlib import Path
from unittest.mock import patch

import pytest

from app.services import game_layout_service
from app.services.path_autodetect_service import PathAutodetectService
from app.utils.generic import get_executable_path
from tests.game_layout_fixtures import make_game_install


@pytest.mark.parametrize(
    "system,new_name,old_names",
    [
        ("Linux", "RimWorld", ("RimWorldLinux64", "RimWorldLinux")),
        ("Windows", "RimWorld.exe", ("RimWorldWin64.exe", "RimWorldWin.exe")),
    ],
)
def test_new_executable_wins_over_leftover_legacy_files(
    tmp_path: Path, system: str, new_name: str, old_names: tuple[str, ...]
) -> None:
    for name in (new_name, *old_names):
        executable = tmp_path / name
        executable.write_bytes(b"game")
        executable.chmod(0o755)
    with patch("platform.system", return_value=system):
        assert get_executable_path(tmp_path) == str(tmp_path / new_name)


@pytest.mark.parametrize("kind", ["mac-internal", "mac-sibling", "linux", "windows"])
def test_content_root_matches_install(tmp_path: Path, kind: str) -> None:
    install = make_game_install(tmp_path / "RimWorld", kind)
    layout = game_layout_service.resolve_game_layout(install.launch_location)
    assert layout is not None
    assert layout.launch_location == install.launch_location
    assert layout.content_root == install.content_root
    assert layout.data_path == install.data_path
    assert layout.local_mods_path == install.mods_path
    assert layout.version_path == install.content_root / "Version.txt"


def test_internal_content_wins_when_both_roots_are_valid(tmp_path: Path) -> None:
    sibling = make_game_install(tmp_path / "RimWorld", "mac-sibling")
    internal = make_game_install(tmp_path / "RimWorld", "mac-internal", "1.6.9999")
    layout = game_layout_service.resolve_game_layout(sibling.launch_location)
    assert layout is not None
    assert layout.content_root == internal.launch_location
    assert layout.version_path.read_text() == "1.6.9999"


def test_existing_mods_symlink_does_not_change_content_root(tmp_path: Path) -> None:
    install = make_game_install(tmp_path / "RimWorld", "mac-sibling")
    (install.launch_location / "Mods").symlink_to(
        install.mods_path, target_is_directory=True
    )
    layout = game_layout_service.resolve_game_layout(install.launch_location)
    assert layout is not None
    assert layout.local_mods_path == install.mods_path


def test_mac_non_steam_markers_accept_sibling_content(tmp_path: Path) -> None:
    install = make_game_install(tmp_path / "RimWorld", "mac-sibling")
    assert PathAutodetectService._looks_like_rimworld_mac_app(install.launch_location)
