from pathlib import Path

from app.models.metadata import metadata_structure
from app.models.metadata.metadata_structure import (
    AboutXmlMod,
    ListedMod,
)


def test_case_insensitive_set_contains() -> None:
    package_id_set = metadata_structure.CaseInsensitiveSet(
        ["TestPackage", "AnotherPackage"]
    )
    assert "TestPackage" in package_id_set
    assert "AnotherPackage" in package_id_set
    assert "NonExistingPackage" not in package_id_set


def test_about_xml_mod_overall_rules() -> None:
    mod = AboutXmlMod()

    assert mod.overall_rules.load_before == set()
    assert mod.overall_rules.load_after == {}
    assert not mod.overall_rules.load_first
    assert not mod.overall_rules.load_last

    mod.about_rules.load_after = metadata_structure.CaseInsensitiveSet(["TestPackage"])
    assert mod.overall_rules.load_after == {}
    mod.clear_cache()
    assert mod.overall_rules.load_after == metadata_structure.CaseInsensitiveSet(
        ["TestPackage"]
    )

    mod.about_rules.load_after = metadata_structure.CaseInsensitiveSet(
        ["AnotherPackage", "testpackage"]
    )
    mod.clear_cache()
    assert mod.overall_rules.load_after == {"testpackage", "anotherpackage"}
    assert mod.overall_rules.load_before == set()

    mod.about_rules.load_before = metadata_structure.CaseInsensitiveSet(
        ["TestPackage1"]
    )
    mod.clear_cache()
    assert mod.overall_rules.load_before == metadata_structure.CaseInsensitiveSet(
        ["TestPackage1"]
    )

    mod.user_rules.load_before = metadata_structure.CaseInsensitiveSet(
        ["AnotherPackage1", "testpackage1"]
    )
    mod.community_rules.load_before = metadata_structure.CaseInsensitiveSet(
        ["AnotherPackage2", "testpackage2"]
    )
    mod.clear_cache()
    assert mod.overall_rules.load_before == {
        "testpackage1",
        "anotherpackage1",
        "testpackage2",
        "anotherpackage2",
    }

    mod.user_rules.load_first = True
    mod.clear_cache()
    assert mod.overall_rules.load_first
    assert not mod.overall_rules.load_last

    mod.community_rules.load_last = True
    mod.clear_cache()
    assert mod.overall_rules.load_first
    assert mod.overall_rules.load_last


class TestPublishedFileId:
    """Tests for ListedMod.published_file_id with corrupt/edge-case files."""

    def test_id_with_whitespace(self, tmp_path: Path) -> None:
        about = tmp_path / "About"
        about.mkdir()
        (about / "PublishedFileId.txt").write_text("  1234567890  \n")
        mod = ListedMod()
        mod.mod_path = tmp_path
        assert mod.published_file_id == "1234567890"

    def test_bom_handled(self, tmp_path: Path) -> None:
        """UTF-8 BOM is stripped by utf-8-sig encoding."""
        about = tmp_path / "About"
        about.mkdir()
        (about / "PublishedFileId.txt").write_bytes(b"\xef\xbb\xbf1234567890")
        mod = ListedMod()
        mod.mod_path = tmp_path
        assert mod.published_file_id == "1234567890"

    def test_no_file_uses_folder_name(self, tmp_path: Path) -> None:
        mod_dir = tmp_path / "1617282896"
        mod_dir.mkdir()
        mod = ListedMod()
        mod.mod_path = mod_dir
        assert mod.published_file_id == "1617282896"
