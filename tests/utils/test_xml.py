import gzip
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from io import TextIOWrapper
from pathlib import Path
from unittest.mock import patch

import pytest
import zstandard as zstd

from app.utils.xml import (
    dict_to_etree,
    etree_to_dict,
    extract_xml_package_ids,
    json_to_xml_write,
    xml_path_to_json,
)


class TestDictToEtree:
    def test_roundtrip(self) -> None:
        original = {"root": {"child": "value", "nested": {"inner": "deep"}}}
        elem = dict_to_etree(original)
        result = etree_to_dict(elem)
        assert result == original


class TestXmlPathToJson:
    def test_gzip_compressed_xml(self, tmp_path: Path) -> None:
        xml_content = b'<?xml version="1.0"?><root><data>gzipped</data></root>'
        gz_file = tmp_path / "test.xml.gz"
        with gzip.open(gz_file, "wb") as f:
            f.write(xml_content)
        result = xml_path_to_json(str(gz_file))
        assert result == {"root": {"data": "gzipped"}}

    def test_zstd_compressed_xml(self, tmp_path: Path) -> None:
        xml_content = b'<?xml version="1.0"?><root><data>zstd</data></root>'
        zstd_file = tmp_path / "test.xml.zst"
        cctx = zstd.ZstdCompressor()
        with open(zstd_file, "wb") as f:
            f.write(cctx.compress(xml_content))
        result = xml_path_to_json(str(zstd_file))
        assert result == {"root": {"data": "zstd"}}

    def test_malformed_xml_falls_back_to_beautifulsoup(self, tmp_path: Path) -> None:
        xml_file = tmp_path / "bad.xml"
        xml_file.write_text("<root><name>Test</name><unclosed>")
        result = xml_path_to_json(str(xml_file))
        assert isinstance(result, dict)


class TestJsonToXmlWrite:
    def test_mid_write_failure_preserves_config(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        target = tmp_path / "ModsConfig.xml"
        original = b"<ModsConfigData><activeMods/></ModsConfigData>\n"
        target.write_bytes(original)
        mode = target.stat().st_mode

        @contextmanager
        def failing_open(
            file: str | int, mode: str, *, encoding: str, closefd: bool = True
        ) -> Iterator[TextIOWrapper]:
            assert mode == "w"
            with open(file, "w", encoding=encoding, closefd=closefd) as stream:
                write = stream.write

                def write_prefix_then_fail(data: str) -> int:
                    write(data[:10])
                    stream.flush()
                    raise OSError("injected disk write failure")

                with patch.object(stream, "write", side_effect=write_prefix_then_fail):
                    yield stream

        monkeypatch.setattr("app.utils.xml.open", failing_open, raising=False)
        with pytest.raises(OSError, match="injected disk write failure"):
            json_to_xml_write(
                {"ModsConfigData": {"version": "1.6"}}, str(target), raise_errs=True
            )

        assert target.read_bytes() == original
        assert target.stat().st_mode == mode
        assert list(tmp_path.iterdir()) == [target]

    def test_replace_failure_preserves_config(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        target = tmp_path / "ModsConfig.xml"
        original = b"<ModsConfigData><activeMods/></ModsConfigData>\n"
        target.write_bytes(original)
        mode = target.stat().st_mode
        data = {"ModsConfigData": {"version": "1.6"}}

        def fail_replace(source: str, destination: str) -> None:
            staging = Path(source)
            assert staging.parent == target.parent.resolve()
            assert xml_path_to_json(source) == data
            assert Path(destination).read_bytes() == original
            raise PermissionError("injected replacement failure")

        monkeypatch.setattr(os, "replace", fail_replace)
        with (
            patch("app.utils.json_utils.time.sleep") as sleep,
            pytest.raises(PermissionError, match="injected replacement failure"),
        ):
            json_to_xml_write(data, str(target), raise_errs=True)

        assert sleep.call_count == 4
        assert target.read_bytes() == original
        assert target.stat().st_mode == mode
        assert list(tmp_path.iterdir()) == [target]

    def test_write_through_config_symlink(self, tmp_path: Path) -> None:
        config_dir = tmp_path / "data"
        config_dir.mkdir()
        target = config_dir / "ModsConfig.xml"
        target.write_bytes(b"<ModsConfigData/>")
        if sys.platform != "win32":
            target.chmod(0o640)
        mode = target.stat().st_mode

        link = tmp_path / "ModsConfig.xml"
        link_target = target.relative_to(tmp_path)
        try:
            link.symlink_to(link_target)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                pytest.skip(
                    "Windows symlink creation requires Developer Mode or privilege"
                )
            raise

        data = {"ModsConfigData": {"version": "1.6"}}
        json_to_xml_write(data, str(link), raise_errs=True)

        assert link.readlink() == link_target
        assert target.stat().st_mode == mode
        assert xml_path_to_json(str(target)) == data
        assert list(config_dir.iterdir()) == [target]

    def test_write_preserves_read_only_config(self, tmp_path: Path) -> None:
        target = tmp_path / "ModsConfig.xml"
        original = b"<ModsConfigData/>"
        target.write_bytes(original)
        target.chmod(0o444)
        before = target.stat()
        try:
            if os.access(target, os.W_OK):
                pytest.skip("Process can write to read-only files")
            with pytest.raises(PermissionError):
                json_to_xml_write(
                    {"ModsConfigData": {"version": "1.6"}}, str(target), raise_errs=True
                )
            assert target.read_bytes() == original
            after = target.stat()
            assert after.st_mode == before.st_mode
            if sys.platform == "win32":
                assert after.st_file_attributes == before.st_file_attributes
            assert list(tmp_path.iterdir()) == [target]
        finally:
            target.chmod(0o600)


VALID_SAVEGAME_XML = """\
<?xml version="1.0"?>
<savegame>
  <meta>
    <modIds>
      <li>ludeon.rimworld</li>
      <li>brrainz.harmony</li>
    </modIds>
  </meta>
</savegame>
"""


class TestExtractXmlPackageIds:
    def test_gzip_savefile(self, tmp_path: Path) -> None:
        gz_file = tmp_path / "save.rws.gz"
        with gzip.open(gz_file, "wb") as f:
            f.write(VALID_SAVEGAME_XML.encode())
        result = extract_xml_package_ids(str(gz_file))
        assert result == {"ludeon.rimworld", "brrainz.harmony"}
