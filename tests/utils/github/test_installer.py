"""Tests for GitHub mod installer: zip extraction, unwrap heuristic, backup/restore."""

from pathlib import Path
from zipfile import ZipFile

import pytest

from app.utils.github.installer import (
    GitHubInstaller,
    UnwrapResult,
    unwrap_extracted_mod,
)


@pytest.fixture
def tmp_mods_dir(tmp_path: Path) -> Path:
    mods = tmp_path / "Mods"
    mods.mkdir()
    return mods


class TestUnwrapExtractedMod:
    def test_single_dir_with_about_xml(self, tmp_path: Path) -> None:
        wrapper = tmp_path / "ModName"
        wrapper.mkdir()
        about_dir = wrapper / "About"
        about_dir.mkdir()
        (about_dir / "About.xml").write_text("<xml/>")

        result = unwrap_extracted_mod(tmp_path)
        assert result == UnwrapResult.UNWRAPPED
        assert (tmp_path / "About" / "About.xml").exists()
        assert not wrapper.exists()

    def test_multiple_top_level_dirs(self, tmp_path: Path) -> None:
        (tmp_path / "DirA").mkdir()
        (tmp_path / "DirB").mkdir()

        result = unwrap_extracted_mod(tmp_path)
        assert result == UnwrapResult.NO_ABOUT_XML


class TestGitHubInstallerExtract:
    def test_extract_zip_slip_protection(
        self, tmp_mods_dir: Path, tmp_path: Path
    ) -> None:
        """ZIP entries with path traversal should be skipped."""
        zip_path = tmp_path / "evil.zip"
        with ZipFile(zip_path, "w") as zf:
            zf.writestr("About/About.xml", "<xml/>")
            zf.writestr("../../../etc/passwd", "evil")

        target = tmp_mods_dir / "SafeMod"
        GitHubInstaller.extract_release_zip(str(zip_path), str(target))

        assert (target / "About" / "About.xml").exists()
        # The traversal entry should NOT have been extracted outside target
        assert not (tmp_mods_dir / ".." / ".." / "etc" / "passwd").exists()


class TestBackupRestore:
    def test_restore_backup(self, tmp_mods_dir: Path) -> None:
        mod_dir = tmp_mods_dir / "TestMod"
        mod_dir.mkdir()
        (mod_dir / "data.txt").write_text("original")

        backup = GitHubInstaller.backup_mod(mod_dir)
        assert not mod_dir.exists()

        GitHubInstaller.restore_backup(backup, mod_dir)
        assert mod_dir.exists()
        assert (mod_dir / "data.txt").read_text() == "original"
        assert not backup.exists()
