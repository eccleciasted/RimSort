from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

import pytest

from app.services.path_autodetect_service import PathAutodetectService


def _vdf_escape(path: Path) -> str:
    """Escape backslashes for VDF format (matches real Steam VDF files on Windows)."""
    return str(path).replace("\\", "\\\\")


def _setup_steam_root(tmp_path: Path, subdir: str) -> Path:
    """Create a fake Steam root with steamapps dir at the given subdir under tmp_path."""
    steam_root = tmp_path / subdir
    steam_root.mkdir(parents=True)
    (steam_root / "steamapps" / "common" / "RimWorld").mkdir(parents=True)
    (steam_root / "steamapps" / "workshop" / "content" / "294100").mkdir(parents=True)
    return steam_root


def _make_service() -> PathAutodetectService:
    """Create a PathAutodetectService (no __init__ setup needed)."""
    return PathAutodetectService()


class TestFindSteamRoot:
    """Tests for PathAutodetectService._find_steam_root()."""

    def test_respects_priority_order(self, tmp_path: Path) -> None:
        first = tmp_path / "first"
        first.mkdir()
        (first / "steamapps").mkdir()

        second = tmp_path / "second"
        second.mkdir()
        (second / "steamapps").mkdir()

        result = _make_service()._find_steam_root([first, second])
        assert result == first


class TestGetLinuxPaths:
    """Tests for PathAutodetectService.get_linux_paths()."""

    def _call(self) -> tuple[Path, Path, Path]:
        return _make_service().get_linux_paths()

    def test_vdf_finds_rimworld_in_secondary_library(self, tmp_path: Path) -> None:
        steam_root = tmp_path / ".steam" / "steam"
        steam_root.mkdir(parents=True)
        (steam_root / "steamapps").mkdir()

        secondary_lib = tmp_path / "games" / "SteamLibrary"
        (secondary_lib / "steamapps" / "common" / "RimWorld").mkdir(parents=True)
        (secondary_lib / "steamapps" / "workshop" / "content" / "294100").mkdir(
            parents=True
        )

        vdf_dir = steam_root / "config"
        vdf_dir.mkdir(parents=True)
        vdf_content = f'"libraryfolders"\n{{\n    "0"\n    {{\n        "path"    "{_vdf_escape(steam_root)}"\n        "apps"\n        {{\n        }}\n    }}\n    "1"\n    {{\n        "path"    "{_vdf_escape(secondary_lib)}"\n        "apps"\n        {{\n            "294100"    "1234567890"\n        }}\n    }}\n}}\n'
        (vdf_dir / "libraryfolders.vdf").write_text(vdf_content)

        with patch("pathlib.Path.home", return_value=tmp_path):
            result = self._call()

        assert result[0] == secondary_lib / "steamapps" / "common" / "RimWorld"
        assert (
            result[2] == secondary_lib / "steamapps" / "workshop" / "content" / "294100"
        )

    def test_proton_config_takes_priority(self, tmp_path: Path) -> None:
        steam_root = _setup_steam_root(tmp_path, ".steam/steam")
        proton_config = (
            steam_root
            / "steamapps"
            / "compatdata"
            / "294100"
            / "pfx"
            / "drive_c"
            / "users"
            / "steamuser"
            / "AppData"
            / "LocalLow"
            / "Ludeon Studios"
            / "RimWorld by Ludeon Studios"
            / "Config"
        )
        proton_config.mkdir(parents=True)

        with patch("pathlib.Path.home", return_value=tmp_path):
            result = self._call()

        assert result[1] == proton_config


class TestGetDarwinPaths:
    """Tests for PathAutodetectService.get_darwin_paths().

    Note: macOS uses "Rimworld" (lowercase w) in hardcoded fallback paths,
    while VDF parsing returns "RimWorld" (capital W). This is fine because
    macOS has a case-insensitive filesystem by default. Tests assert the
    exact casing each code path produces.
    """

    def _call(self) -> tuple[Path, Path, Path]:
        return _make_service().get_darwin_paths()

    @staticmethod
    def _make_darwin_steam_root(tmp_path: Path) -> Path:
        """Create a minimal macOS Steam root directory tree."""
        steam_root = tmp_path / "Library" / "Application Support" / "Steam"
        steam_root.mkdir(parents=True)
        (steam_root / "steamapps").mkdir()
        return steam_root

    def test_vdf_based_detection(self, tmp_path: Path) -> None:
        steam_root = self._make_darwin_steam_root(tmp_path)
        (steam_root / "steamapps" / "common" / "RimWorld" / "RimworldMac.app").mkdir(
            parents=True
        )
        (steam_root / "steamapps" / "workshop" / "content" / "294100").mkdir(
            parents=True
        )
        vdf_dir = steam_root / "config"
        vdf_dir.mkdir(parents=True)
        vdf_content = f'"libraryfolders"\n{{\n    "0"\n    {{\n        "path"    "{_vdf_escape(steam_root)}"\n        "apps"\n        {{\n            "294100"    "1234567890"\n        }}\n    }}\n}}\n'
        (vdf_dir / "libraryfolders.vdf").write_text(vdf_content)

        with patch("pathlib.Path.home", return_value=tmp_path):
            result = self._call()

        # VDF returns "RimWorld" (capital W)
        assert (
            result[0]
            == steam_root / "steamapps" / "common" / "RimWorld" / "RimworldMac.app"
        )

    def test_fallback_when_no_vdf(self, tmp_path: Path) -> None:
        steam_root = self._make_darwin_steam_root(tmp_path)
        service = _make_service()

        with (
            patch("pathlib.Path.home", return_value=tmp_path),
            patch.object(service, "_macos_game_app_roots", return_value=()),
        ):
            result = service.get_darwin_paths()

        # Fallback uses canonical "RimWorld" casing when no .app bundle found on disk
        expected_game = (
            steam_root / "steamapps" / "common" / "RimWorld" / "RimWorldMac.app"
        )
        assert result[0] == expected_game


class TestVdfEdgeCases:
    """Tests for VDF parsing edge cases in path autodetection."""

    def _call_linux(self) -> tuple[Path, Path, Path]:
        return _make_service().get_linux_paths()

    def test_malformed_vdf_falls_back_to_default(self, tmp_path: Path) -> None:
        steam_root = tmp_path / ".steam" / "steam"
        steam_root.mkdir(parents=True)
        (steam_root / "steamapps").mkdir()
        vdf_dir = steam_root / "config"
        vdf_dir.mkdir()
        (vdf_dir / "libraryfolders.vdf").write_text("this is not valid vdf {{{")

        with patch("pathlib.Path.home", return_value=tmp_path):
            result = self._call_linux()

        assert result[0] == steam_root / "steamapps" / "common" / "RimWorld"
        assert result[2] == steam_root / "steamapps" / "workshop" / "content" / "294100"


class TestLooksLikeRimworldDir:
    """Tests for PathAutodetectService._looks_like_rimworld_dir()."""

    def test_rejects_lookalike_folder_without_markers(self, tmp_path: Path) -> None:
        game_dir = tmp_path / "RimWorld"
        game_dir.mkdir()
        (game_dir / "readme.txt").write_text("hello")

        assert not _make_service()._looks_like_rimworld_dir(game_dir)


class TestNonSteamMacGameSearch:
    """Tests for the GOG-style .app search on macOS."""

    @staticmethod
    def _make_gog_bundle(apps_root: Path, name: str = "RimWorld.app") -> Path:
        """Create a Ludeon-layout RimWorld .app bundle inside apps_root."""
        bundle = apps_root / name
        (bundle / "Contents" / "Resources").mkdir(parents=True)
        (bundle / "Data").mkdir()
        (bundle / "Mods").mkdir()
        (bundle / "Version.txt").write_text("1.6.4871 rev573\n")
        return bundle

    def test_finds_gog_bundle_in_applications(self, tmp_path: Path) -> None:
        apps_root = tmp_path / "Applications"
        apps_root.mkdir()
        bundle = self._make_gog_bundle(apps_root)
        service = _make_service()

        with patch.object(
            service,
            "_macos_game_app_roots",
            return_value=(tmp_path / "missing", apps_root),
        ):
            result = service._find_non_steam_game_folder_macos()

        assert result == bundle


class TestNonSteamLinuxGameSearch:
    """Tests for the GOG-style game search on Linux."""

    @staticmethod
    def _make_game_dir(path: Path) -> Path:
        """Create a directory carrying RimWorld content markers."""
        path.mkdir(parents=True)
        (path / "Version.txt").write_text("1.6.4871 rev573\n")
        (path / "Data").mkdir()
        (path / "Mods").mkdir()
        return path

    @staticmethod
    def _write_heroic_metadata(tmp_path: Path, payload: str) -> None:
        heroic_config = tmp_path / ".config" / "heroic" / "gog_store"
        heroic_config.mkdir(parents=True)
        (heroic_config / "installed.json").write_text(payload)

    def test_steam_installation_wins_over_non_steam(self, tmp_path: Path) -> None:
        steam_root = _setup_steam_root(tmp_path, ".steam/steam")
        self._make_game_dir(tmp_path / "GOG Games" / "RimWorld" / "game")

        with (
            patch("pathlib.Path.home", return_value=tmp_path),
            patch("sys.platform", "linux"),
        ):
            result = _make_service().get_linux_paths()

        assert result[0] == steam_root / "steamapps" / "common" / "RimWorld"


class TestNonSteamWindowsGameSearch:
    """Tests for the GOG-style game search on Windows (runs on any platform)."""

    @staticmethod
    def _make_windows_game_dir(path: Path) -> Path:
        """Create a directory carrying Windows RimWorld content markers."""
        path.mkdir(parents=True)
        (path / "Version.txt").write_text("1.6.4871 rev573\n")
        (path / "RimWorldWin64.exe").write_bytes(b"MZ")
        return path

    def test_get_windows_paths_falls_back_to_non_steam_install(
        self, tmp_path: Path
    ) -> None:
        game_dir = self._make_windows_game_dir(tmp_path / "GOG Games" / "RimWorld")
        service = _make_service()

        with (
            patch("pathlib.Path.home", return_value=tmp_path),
            patch(
                "app.services.path_autodetect_service.find_steam_folder",
                return_value=("C:/MissingSteam", False),
            ),
            patch(
                "app.services.path_autodetect_service.find_steam_rimworld",
                return_value="",
            ),
            patch.object(
                service,
                "_find_non_steam_game_folder_windows",
                return_value=game_dir,
            ),
        ):
            result = service.get_windows_paths()

        assert result[0] == game_dir

    @pytest.mark.parametrize("value_name", ["path", "exe", "EXE"])
    def test_gog_registry_lookup_uses_supported_values(
        self, tmp_path: Path, value_name: str
    ) -> None:
        game_dir = self._make_windows_game_dir(tmp_path / "CustomDrive" / "RimWorld")
        registry_value = (
            str(game_dir)
            if value_name == "path"
            else str(game_dir / "RimWorldWin64.exe")
        )
        fake_winreg = _FakeWinreg(
            {
                "SOFTWARE": {
                    "WOW6432Node": {
                        "GOG.com": {
                            "Games": {
                                "1207658903": {
                                    "__values__": {value_name: registry_value}
                                }
                            }
                        }
                    }
                }
            }
        )

        with (
            patch.dict("sys.modules", {"winreg": fake_winreg}),
            patch("sys.platform", "win32"),
        ):
            result = _make_service()._find_gog_registry_game_folder()

        assert result == game_dir


class _FakeWinreg:
    """Minimal winreg stand-in serving a fixed key tree (read-only)."""

    HKEY_LOCAL_MACHINE = "HKEY_LOCAL_MACHINE"

    def __init__(self, tree: dict[str, Any]) -> None:
        self._tree: dict[str, Any] = tree

    class _Key:
        def __init__(self, subkeys: dict[str, Any], values: dict[str, object]) -> None:
            self._subkeys: dict[str, Any] = subkeys
            self._values: dict[str, object] = values

        def __enter__(self) -> _FakeWinreg._Key:
            return self

        def __exit__(self, *args: object) -> None:
            pass

    def OpenKey(self, root: str | _FakeWinreg._Key, path: str) -> _FakeWinreg._Key:
        # winreg.OpenKey accepts either a predefined root key or an already
        # opened key; relative paths resolve against the latter's subkeys.
        node: dict[str, Any] = (
            root._subkeys if isinstance(root, self._Key) else self._tree
        )
        normalized = path.replace("/", "\\")
        for part in normalized.split("\\"):
            child: Any = node.get(part)
            if not isinstance(child, dict):
                raise FileNotFoundError(path)
            node = child
        raw_values: Any = node.get("__values__", {})
        values: dict[str, object] = (
            cast("dict[str, object]", raw_values)
            if isinstance(raw_values, dict)
            else {}
        )
        return self._Key(node, values)

    def EnumKey(self, key: _FakeWinreg._Key, index: int) -> str:
        names = [n for n in key._subkeys if n != "__values__"]
        if index >= len(names):
            raise OSError("no more data")
        return names[index]

    def QueryValueEx(
        self, key: _FakeWinreg._Key, value_name: str
    ) -> tuple[object, str]:
        if value_name not in key._values:
            raise FileNotFoundError(value_name)
        return (key._values[value_name], "REG_SZ")
