from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication, QLineEdit

from app.controllers.settings_controller import SettingsController
from app.controllers.settings_tabs.locations_tab_controller import (
    LocationsTabController,
)
from app.views.settings_dialog import SettingsDialog
from tests.game_layout_fixtures import make_game_install


def _controller(game_folder: Path) -> SettingsController:
    controller = SettingsController.__new__(SettingsController)
    untyped_controller = cast(Any, controller)
    untyped_controller.settings = SimpleNamespace(
        game=SimpleNamespace(game_folder=str(game_folder))
    )
    untyped_controller.tr = lambda text, *args: text
    return controller


def test_local_mods_validation_rejects_different_existing_folder(
    tmp_path: Path,
) -> None:
    install = make_game_install(tmp_path / "RimWorld", "linux")
    other_folder = tmp_path / "OtherMods"
    other_folder.mkdir()
    is_valid, error = _controller(
        install.launch_location
    )._validate_local_mods_location(str(other_folder))
    assert not is_valid
    assert "Mods" in error


def test_local_mods_validation_accepts_sibling_and_workaround_symlink(
    tmp_path: Path,
) -> None:
    install = make_game_install(tmp_path / "RimWorld", "mac-sibling")
    controller = _controller(install.launch_location)
    assert controller._validate_local_mods_location(str(install.mods_path)) == (
        True,
        "",
    )
    link = install.launch_location / "Mods"
    link.symlink_to(install.mods_path, target_is_directory=True)
    assert controller._validate_local_mods_location(str(link)) == (True, "")


@pytest.mark.parametrize("resolved", [True, False])
def test_choosing_game_uses_derived_mods_or_keeps_explicit_path(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    resolved: bool,
) -> None:
    install = make_game_install(tmp_path / "RimWorld", "mac-sibling")
    if not resolved:
        from shutil import rmtree

        rmtree(install.data_path)
    controller = LocationsTabController.__new__(LocationsTabController)
    controller._validate_game_location = lambda path: (True, "")
    controller._path_selected_callback = lambda path: None
    dialog = MagicMock(spec=SettingsDialog)
    dialog.local_mods_folder_location = QLineEdit("existing explicit path")
    monkeypatch.setattr(
        "app.controllers.settings_tabs.locations_tab_controller.show_dialogue_file",
        lambda **kwargs: str(install.launch_location),
    )
    assert controller._on_game_choose(dialog) == str(install.launch_location)
    assert dialog.local_mods_folder_location.text() == (
        str(install.mods_path) if resolved else "existing explicit path"
    )
