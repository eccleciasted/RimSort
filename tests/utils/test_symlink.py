import os
import sys
from pathlib import Path

import pytest

from app.utils.symlink import (
    SymlinkDstNotEmptyError,
    create_symlink,
)


@pytest.mark.skipif(sys.platform == "win32", reason="Unix symlink tests")
class TestCreateSymlink:
    def test_basic_symlink_creation(self, tmp_path: Path) -> None:
        src = tmp_path / "source"
        src.mkdir()
        dst = tmp_path / "link"
        create_symlink(str(src), str(dst))
        assert dst.is_symlink()
        assert os.readlink(dst) == str(src)

    def test_dst_existing_symlink_recreated(self, tmp_path: Path) -> None:
        src1 = tmp_path / "src1"
        src1.mkdir()
        src2 = tmp_path / "src2"
        src2.mkdir()
        dst = tmp_path / "link"
        os.symlink(src1, dst)
        create_symlink(str(src2), str(dst))
        assert os.readlink(dst) == str(src2)

    def test_dst_nonempty_dir_raises_without_force(self, tmp_path: Path) -> None:
        src = tmp_path / "source"
        src.mkdir()
        dst = tmp_path / "dest"
        dst.mkdir()
        (dst / "file.txt").write_text("content")
        with pytest.raises(SymlinkDstNotEmptyError):
            create_symlink(str(src), str(dst))
