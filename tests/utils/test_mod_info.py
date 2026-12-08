import pytest

from app.utils.mod_info import (
    STEAM,
    ModInfo,
    parse_major_minor,
)


class TestFromMetadata:
    def test_basic_metadata(self) -> None:
        metadata = {
            "name": "Cool Mod",
            "authors": "Author1",
            "packageid": "cool.mod",
            "publishedfileid": "99999",
            "supportedversions": {"li": ["1.4", "1.5"]},
            "data_source": "workshop",
            "path": "/mods/cool",
        }
        info = ModInfo.from_metadata("key-1", metadata)
        assert info.name == "Cool Mod"
        assert info.packageid == "cool.mod"
        assert info.source == STEAM
        assert info.published_file_id == "99999"
        assert "1.4" in info.supported_versions
        assert "1.5" in info.supported_versions


class TestParseSupportedVersions:
    def test_dict_with_list(self) -> None:
        result = ModInfo._parse_supported_versions_static({"li": ["1.4", "1.3"]})
        assert result == "1.3, 1.4"


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("1.6", (1, 6)),
        (" 1.10 ", (1, 10)),
        ("1.6.4", (1, 6)),
        ("1", None),
        ("", None),
        ("Unknown", None),
        ("bogus", None),
        ("1.x", None),
    ],
)
def test_parse_major_minor(version: str, expected: tuple[int, int] | None) -> None:
    assert parse_major_minor(version) == expected
