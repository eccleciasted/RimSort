import time
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

from app.utils.files import (
    cleanup_old_backups,
    create_saves_backup,
    subfolder_contains_candidate_path,
)


class TestSubfolderContainsCandidatePath:
    def test_finds_dll_nested_inside_assemblies(self, tmp_path: Path) -> None:
        candidate = tmp_path / "Assemblies" / "net472"
        candidate.mkdir(parents=True)
        (candidate / "mod.dll").write_text("dll")
        assert (
            subfolder_contains_candidate_path(tmp_path, "Assemblies", "*.dll") is True
        )


class TestCleanupOldBackups:
    def _create_backups(self, backup_dir: Path, count: int) -> list[Path]:
        backups = []
        for i in range(count):
            f = backup_dir / f"Saves_{i:04d}.zip"
            f.write_text(f"backup {i}")
            time.sleep(0.01)
            backups.append(f)
        return backups

    def test_keeps_specified_number(self, tmp_path: Path) -> None:
        self._create_backups(tmp_path, 5)
        cleanup_old_backups(tmp_path, keep=2)
        remaining = list(tmp_path.glob("Saves_*.zip"))
        assert len(remaining) == 2


class TestCreateSavesBackup:
    def test_creates_backup_zip(self, tmp_path: Path) -> None:
        saves = tmp_path / "Saves"
        saves.mkdir()
        (saves / "save1.rws").write_text("save data 1")
        (saves / "save2.rws").write_text("save data 2")
        backup_dir = tmp_path / "backups"

        settings = MagicMock()
        settings.auto_backup_compression_count = -1
        settings.auto_backup_retention_count = 5

        result = create_saves_backup(saves, backup_dir, settings)
        assert result is not None
        assert Path(result).exists()
        with zipfile.ZipFile(result) as zf:
            names = zf.namelist()
            assert "save1.rws" in names
            assert "save2.rws" in names
