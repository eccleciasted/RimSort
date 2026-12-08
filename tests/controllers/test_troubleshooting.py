from pathlib import Path
from shutil import rmtree
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication

from app.controllers.troubleshooting_controller import TroubleshootingController
from app.models.game_setup import GameSetup
from app.models.settings import Settings
from app.utils.steam.steamfiles.wrapper import dict_to_acf
from app.views.troubleshooting_dialog import TroubleshootingDialog
from tests.game_layout_fixtures import make_game_install


@pytest.fixture
def setup_test_environment(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Setup temporary directories and minimal files for testing."""
    game_dir = tmp_path / "game"
    config_dir = tmp_path / "config"
    steam_mods_dir = tmp_path / "steam_mods"

    game_dir.mkdir()
    config_dir.mkdir()
    steam_mods_dir.mkdir()

    (game_dir / "Mods").mkdir()
    (game_dir / "Data").mkdir()
    (game_dir / "Version.txt").write_text("1.6.4871")
    (config_dir / "ModsConfig.xml").write_text("<ModsConfigData></ModsConfigData>")
    (config_dir / "Prefs.xml").write_text("<PrefsData></PrefsData>")

    return game_dir, config_dir, steam_mods_dir


@pytest.fixture
def troubleshooting_controller(
    qapp: QApplication, setup_test_environment: tuple[Path, Path, Path]
) -> tuple[TroubleshootingController, Path, Path, Path]:
    """Create TroubleshootingController with mock settings and dialog."""
    game_dir, config_dir, steam_mods_dir = setup_test_environment

    settings = Settings()
    mock_instance = GameSetup()
    mock_instance.game_folder = str(game_dir)
    mock_instance.config_folder = str(config_dir)
    mock_instance.workshop_folder = str(steam_mods_dir)

    settings.game = mock_instance

    dialog = TroubleshootingDialog()
    controller = TroubleshootingController(settings, dialog)

    return controller, game_dir, config_dir, steam_mods_dir


def test_clear_mods_targets_sibling_content(
    tmp_path: Path,
    troubleshooting_controller: tuple[TroubleshootingController, Path, Path, Path],
) -> None:
    controller, _game, config, _workshop = troubleshooting_controller
    install = make_game_install(tmp_path / "RimWorld", "mac-sibling")
    controller.settings.game.game_folder = str(install.launch_location)
    mod = install.mods_path / "local-mod.txt"
    mod.write_text("local")
    with patch(
        "app.controllers.troubleshooting_controller.show_dialogue_conditional",
        return_value=True,
    ):
        controller._on_clear_mods_button_clicked()
    assert not mod.exists()
    assert install.mods_path.is_dir()
    assert (install.data_path / "Core" / "About" / "About.xml").exists()
    assert (config / "ModsConfig.xml").exists()


def test_unresolved_clear_mods_does_not_delete_or_overwrite(
    troubleshooting_controller: tuple[TroubleshootingController, Path, Path, Path],
) -> None:
    controller, game, config, _workshop = troubleshooting_controller
    rmtree(game / "Data")
    mod = game / "Mods" / "keep.txt"
    mod.write_text("keep")
    original = (config / "ModsConfig.xml").read_bytes()
    with patch(
        "app.controllers.troubleshooting_controller.show_dialogue_conditional",
        return_value=True,
    ):
        controller._on_clear_mods_button_clicked()
    assert mod.read_text() == "keep"
    assert (config / "ModsConfig.xml").read_bytes() == original


def test_game_deletion_does_not_expand_from_bundle_to_parent(
    tmp_path: Path,
    troubleshooting_controller: tuple[TroubleshootingController, Path, Path, Path],
) -> None:
    controller, _game, _config, _workshop = troubleshooting_controller
    install = make_game_install(tmp_path / "RimWorld", "mac-sibling")
    controller.settings.game.game_folder = str(install.launch_location)
    sentinel = install.content_root / "keep.txt"
    sentinel.write_text("keep")
    controller._delete_game_files()
    assert sentinel.read_text() == "keep"
    assert (install.data_path / "Core" / "About" / "About.xml").exists()
    assert install.mods_path.exists()


class TestGameFilesRecovery:
    """Tests for game files recovery operations."""

    def test_preserves_local_mods(
        self,
        troubleshooting_controller: tuple[TroubleshootingController, Path, Path, Path],
    ) -> None:
        """Test that game files deletion preserves Mods folder."""
        controller, game_dir, _, _ = troubleshooting_controller

        mods_dir = game_dir / "Mods"
        test_mod = mods_dir / "TestMod"
        test_mod.mkdir()
        (test_mod / "About.xml").write_text("<ModMetaData></ModMetaData>")

        (game_dir / "test.txt").write_text("test")

        with patch("app.controllers.troubleshooting_controller.platform_specific_open"):
            controller._delete_game_files()
            assert test_mod.exists()
            assert not (game_dir / "test.txt").exists()


class TestSteamModsRecovery:
    """Tests for Steam Workshop mods recovery operations."""

    def test_deletes_steam_mods(
        self,
        troubleshooting_controller: tuple[TroubleshootingController, Path, Path, Path],
    ) -> None:
        """Test that Steam Workshop mods are deleted."""
        controller, _, _, steam_mods_dir = troubleshooting_controller

        test_mod = steam_mods_dir / "123456789"
        test_mod.mkdir()
        (test_mod / "About.xml").write_text("<ModMetaData></ModMetaData>")

        with patch("app.controllers.troubleshooting_controller.platform_specific_open"):
            controller._delete_steam_mods()
            assert not test_mod.exists()


class TestConfigRecovery:
    """Tests for mod and game configuration recovery operations."""

    def test_mod_config_deletion_preserves_core_files(
        self,
        troubleshooting_controller: tuple[TroubleshootingController, Path, Path, Path],
    ) -> None:
        """Test mod config deletion preserves ModsConfig.xml and Prefs.xml."""
        controller, _, config_dir, _ = troubleshooting_controller

        (config_dir / "test.xml").write_text("<TestData></TestData>")
        (config_dir / "ModsConfig.xml").write_text("<ModsConfigData></ModsConfigData>")
        (config_dir / "Prefs.xml").write_text("<PrefsData></PrefsData>")

        controller._delete_mod_configs()
        assert (config_dir / "ModsConfig.xml").exists()
        assert (config_dir / "Prefs.xml").exists()
        assert not (config_dir / "test.xml").exists()


class TestSteamUtilities:
    def test_steam_cleanup_orphaned_workshop_with_orphans(
        self,
        troubleshooting_controller: tuple[TroubleshootingController, Path, Path, Path],
        tmp_path: Path,
    ) -> None:
        """Test successful cleanup of orphaned workshop entries."""
        controller, _, _, _ = troubleshooting_controller

        # Build proper directory structure for ACF path computation
        workshop_base = tmp_path / "steamapps" / "workshop"
        content_dir = workshop_base / "content" / "294100"
        content_dir.mkdir(parents=True)

        # Create some mod directories
        (content_dir / "111").mkdir()
        (content_dir / "222").mkdir()

        # Write ACF file at the expected location
        acf_path = workshop_base / "appworkshop_294100.acf"
        acf_data = {
            "AppWorkshop": {
                "appid": "294100",
                "SizeOnDisk": "0",
                "NeedsUpdate": "0",
                "NeedsDownload": "0",
                "TimeLastUpdated": "0",
                "TimeLastAppRan": "0",
                "LastBuildID": "0",
                "WorkshopItemsInstalled": {
                    "111": {
                        "size": "100",
                        "timeupdated": "1700000000",
                        "manifest": "123",
                    },
                    "222": {
                        "size": "100",
                        "timeupdated": "1700000000",
                        "manifest": "123",
                    },
                    "333": {
                        "size": "100",
                        "timeupdated": "1700000000",
                        "manifest": "123",
                    },
                },
                "WorkshopItemDetails": {
                    "111": {
                        "manifest": "123",
                        "timeupdated": "1700000000",
                        "timetouched": "1700000000",
                    },
                    "222": {
                        "manifest": "123",
                        "timeupdated": "1700000000",
                        "timetouched": "1700000000",
                    },
                    "333": {
                        "manifest": "123",
                        "timeupdated": "1700000000",
                        "timetouched": "1700000000",
                    },
                },
            }
        }
        dict_to_acf(data=acf_data, path=str(acf_path))

        # Point the controller at our directory structure
        controller.settings.game.workshop_folder = str(content_dir)

        with (
            patch(
                "app.controllers.troubleshooting_controller.show_dialogue_conditional",
                return_value=True,
            ),
            patch(
                "app.controllers.troubleshooting_controller.show_information"
            ) as mock_info,
        ):
            controller._on_steam_cleanup_orphaned_workshop_clicked()
            mock_info.assert_called_once()
            assert "Cleanup Complete" in str(mock_info.call_args)

        # Verify the ACF file no longer contains "333"
        from app.utils.acf_utils import load_acf_from_path

        updated = load_acf_from_path(acf_path)
        assert "333" not in updated["AppWorkshop"]["WorkshopItemsInstalled"]
        assert "333" not in updated["AppWorkshop"]["WorkshopItemDetails"]
        assert "111" in updated["AppWorkshop"]["WorkshopItemsInstalled"]
        assert "222" in updated["AppWorkshop"]["WorkshopItemsInstalled"]
