from pathlib import Path

import pytest

from app.services.mod_list_parser import (
    ModListFormatError,
    parse_mod_list_file,
)

FIXTURES = Path(__file__).parent.parent / "data" / "mod_lists"


class TestModListParser:
    def test_parse_mods_config_xml(self) -> None:
        parsed = parse_mod_list_file(FIXTURES / "mods_config.xml")
        assert parsed.source_format == "mods_config_xml"
        assert "author.testmod" in parsed.package_ids
        assert parsed.game_version == "1.5"

    def test_parse_rimsort_json_with_xml_extension(self) -> None:
        parsed = parse_mod_list_file(FIXTURES / "rimsort_json.xml")
        assert parsed.source_format == "rimsort_json"
        assert parsed.package_ids == ["ludeon.rimworld", "author.jsonmod"]

    def test_parse_empty_mods_config_xml(self, tmp_path: Path) -> None:
        empty = tmp_path / "empty.xml"
        empty.write_text("<ModsConfigData></ModsConfigData>", encoding="utf-8")
        parsed = parse_mod_list_file(empty)
        assert parsed.source_format == "mods_config_xml"
        assert parsed.package_ids == []
        assert parsed.known_expansions == []

    def test_invalid_json_raises(self, tmp_path: Path) -> None:
        bad_json = tmp_path / "broken.json"
        bad_json.write_text("{not valid json", encoding="utf-8")
        with pytest.raises(ModListFormatError, match="Invalid JSON"):
            parse_mod_list_file(bad_json)

    def test_savegame_xml_source_format(self, tmp_path: Path) -> None:
        save_xml = tmp_path / "save.xml"
        save_xml.write_text(
            "<savegame><ModsConfigData><version>1.4</version></ModsConfigData></savegame>",
            encoding="utf-8",
        )
        parsed = parse_mod_list_file(save_xml)
        assert parsed.source_format == "savegame"
        assert parsed.package_ids == []
