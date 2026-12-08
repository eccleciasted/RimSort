from collections.abc import Generator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.models.metadata.metadata_structure import (
    AboutXmlMod,
    BaseRules,
    CaseInsensitiveStr,
    Rules,
)


def make_listed_mod(
    path: str,
    name: str = "Unknown Mod",
    package_id: str = "unknown.mod",
    load_after: set[str] | None = None,
    load_before: set[str] | None = None,
    load_first: bool = False,
    load_last: bool = False,
) -> AboutXmlMod:
    """Build a typed AboutXmlMod for sorting tests."""
    about_rules = BaseRules()
    if load_after:
        for pid in load_after:
            about_rules.load_after.add(CaseInsensitiveStr(pid))
    if load_before:
        for pid in load_before:
            about_rules.load_before.add(CaseInsensitiveStr(pid))

    mod = AboutXmlMod(
        name=name,
        package_id=CaseInsensitiveStr(package_id),
        about_rules=about_rules,
        community_rules=Rules(load_first=load_first, load_last=load_last),
    )
    mod.mod_path = Path(path)
    return mod


@pytest.fixture
def metadata_controller_mock() -> Generator[MagicMock]:
    """Mock MetadataController.instance() for mod_sorting tests (PR 3 scope).

    Sets up an empty mods_metadata dict. Tests should populate
    it via the returned mock: mock.mods_metadata = {...}
    """
    with patch(
        "app.controllers.metadata_controller.MetadataController.instance"
    ) as mock_instance:
        mock = MagicMock()
        mock.mods_metadata = {}
        mock_instance.return_value = mock
        yield mock
