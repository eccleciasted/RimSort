"""Tests for app.sort.mod_sorting -- inactive mods list sorting helpers."""

import os
import sys
from collections.abc import Generator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from PySide6.QtTest import QSignalSpy

from app.models.metadata.metadata_structure import (
    AboutXmlMod,
    CaseInsensitiveStr,
    ListedMod,
)
from app.sort.mod_sorting import (
    FolderSizeRequestWorker,
    ModsPanelSortKey,
    get_dir_size,
    sort_paths,
)


def _make_listed_mod(
    path: str,
    name: str = "Unknown Mod",
    package_id: str | None = None,
    authors: list[str] | None = None,
    mod_version: str = "",
) -> ListedMod | AboutXmlMod:
    """Build a typed ListedMod or AboutXmlMod for sorting tests.

    If package_id is provided, builds an AboutXmlMod; otherwise a ListedMod.
    """
    mod: ListedMod | AboutXmlMod
    if package_id is not None:
        mod = AboutXmlMod(
            name=name,
            package_id=CaseInsensitiveStr(package_id),
            authors=authors or [],
            mod_version=mod_version,
        )
    else:
        mod = ListedMod(name=name)
    mod.mod_path = Path(path)
    return mod


@pytest.fixture(autouse=True)
def _clear_folder_size_cache() -> Generator[None]:
    """Clear the module-level folder size cache between tests."""
    yield
    from app.sort.mod_sorting import _FOLDER_SIZE_CACHE

    _FOLDER_SIZE_CACHE.clear()


# ---------------------------------------------------------------------------
# path_no_key -- identity function
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# path_to_mod_name
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# path_to_packageid
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# path_to_version
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# path_to_mod_color -- now uses path_to_color dict, not metadata
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# path_to_author
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# path_to_filesystem_modified_time
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# path_to_folder_size
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# get_dir_size -- real filesystem via tmp_path
# ---------------------------------------------------------------------------


class TestGetDirSize:
    def test_nested_directories(self, tmp_path: Path) -> None:
        sub = tmp_path / "sub"
        sub.mkdir()
        (tmp_path / "top.txt").write_bytes(b"top")
        (sub / "nested.txt").write_bytes(b"nested")
        assert get_dir_size(str(tmp_path)) == 9


def _make_dir_link(link: Path, target: Path) -> None:
    """Create a directory junction (Windows) or directory symlink (POSIX).

    :param link: The link/junction path to create.
    :param target: The directory the link points to.
    """
    if sys.platform == "win32":
        from _winapi import CreateJunction

        CreateJunction(str(target), str(link))
    else:
        os.symlink(str(target), str(link), target_is_directory=True)


# ---------------------------------------------------------------------------
# get_dir_size -- link/junction cycle handling
# ---------------------------------------------------------------------------


class TestGetDirSizeLinkHandling:
    def test_junction_cycle_terminates(self, tmp_path: Path) -> None:
        mod = tmp_path / "mod"
        mod.mkdir()
        (mod / "file.txt").write_bytes(b"abc")
        _make_dir_link(mod / "loop", mod)
        assert get_dir_size(str(mod)) == 3

    def test_visited_realpath_guards_symmetric_cycle(self, tmp_path: Path) -> None:
        a = tmp_path / "a"
        b = tmp_path / "b"
        a.mkdir()
        b.mkdir()
        a_file = a / "contents.bin"

        class _FakeEntry:
            def __init__(self, path: Path, is_dir: bool, size: int = 0) -> None:
                self.path = str(path)
                self._is_dir = is_dir
                self._size = size

            def is_dir(self) -> bool:
                return self._is_dir

            def is_file(self) -> bool:
                return not self._is_dir

            def is_symlink(self) -> bool:
                return False

            def stat(self) -> SimpleNamespace:
                return SimpleNamespace(st_size=self._size)

        def fake_scan(current: str) -> list[_FakeEntry]:
            current_path = Path(current)
            if current_path == a:
                return [
                    _FakeEntry(a_file, is_dir=False, size=7),
                    _FakeEntry(b, is_dir=True),
                ]
            if current_path == b:
                return [_FakeEntry(a, is_dir=True)]
            return [_FakeEntry(a, is_dir=True)]

        with patch(
            "app.sort.mod_sorting.scanpath",
            side_effect=fake_scan,
        ):
            assert get_dir_size(str(tmp_path)) == 7


class TestFolderSizeRequestWorker:
    def test_result_emits_folder_size_above_signed_32_bit_limit(
        self, tmp_path: Path, mock_metadata_controller: Any
    ) -> None:
        mod = _make_listed_mod(str(tmp_path))
        mock_metadata_controller.mods_metadata = {str(tmp_path): mod}
        large_size = 2**31
        large_file = tmp_path / "large-mod-asset.bin"
        with large_file.open("wb") as file:
            file.seek(large_size - 1)
            file.write(bytes(1))

        worker = FolderSizeRequestWorker()
        spy = QSignalSpy(worker.result)

        worker.requested.emit(str(tmp_path), 7)

        assert spy.count() == 1
        assert spy.at(0) == [str(tmp_path), 7, large_size]


# ---------------------------------------------------------------------------
# path_to_mod_tags
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# get_mod_metadata
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# get_cached_metadata_for_batch
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# _build_sort_key_map
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# sort_paths -- orchestration
# ---------------------------------------------------------------------------


class TestSortPaths:
    def _make_cached(self) -> tuple[dict[str, ListedMod | None], list[str]]:
        mod_z = _make_listed_mod("/mods/z", name="Zebra")
        mod_a = _make_listed_mod("/mods/a", name="Alpha")
        mod_m = _make_listed_mod("/mods/m", name="Middle")
        cached: dict[str, ListedMod | None] = {
            "/mods/z": mod_z,
            "/mods/a": mod_a,
            "/mods/m": mod_m,
        }
        paths = ["/mods/z", "/mods/a", "/mods/m"]
        return cached, paths

    def test_sort_by_modname_ascending(self) -> None:
        cached, paths = self._make_cached()
        result = sort_paths(
            paths,
            ModsPanelSortKey.MODNAME,
            descending=False,
            cached_metadata=cached,
        )
        assert result == ["/mods/a", "/mods/m", "/mods/z"]

    def test_sort_by_modname_descending(self) -> None:
        cached, paths = self._make_cached()
        result = sort_paths(
            paths,
            ModsPanelSortKey.MODNAME,
            descending=True,
            cached_metadata=cached,
        )
        assert result == ["/mods/z", "/mods/m", "/mods/a"]


# ---------------------------------------------------------------------------
# DEFAULT_REVERSE_FLAGS and ModsPanelSortKey
# ---------------------------------------------------------------------------
