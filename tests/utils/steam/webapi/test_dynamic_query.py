"""Tests for DynamicQuery caching and re-processing of WebAPI responses."""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.utils.steam.webapi.wrapper import DynamicQuery


@pytest.fixture
def dq() -> DynamicQuery:
    """Create a DynamicQuery with a mocked API, bypassing QObject.__init__."""
    with patch.object(DynamicQuery, "__init__", lambda self: None):
        obj = DynamicQuery.__new__(DynamicQuery)
        obj.apikey = "x" * 32
        obj.appid = 294100
        obj.expiry = 0
        obj.get_appid_deps = False
        obj.callback = lambda msg: None
        obj.api = MagicMock()  # type: ignore[assignment]
        obj.database = {}
        obj.next_cursor = "*"
        obj.pagenum = 1
        obj.pages = 1
        obj.publishedfileids = []
        obj.total = 0
        return obj


def _make_mod(
    pfid: str,
    title: str,
    children: list[str] | None = None,
    result: int = 1,
) -> dict[str, Any]:
    """Build a publishedfiledetails dict for testing."""
    detail: dict[str, Any] = {
        "publishedfileid": pfid,
        "result": result,
        "title": title,
    }
    if children:
        detail["children"] = [{"publishedfileid": c} for c in children]
    return detail


def _skeleton(pfid: str) -> dict[str, str]:
    """Build a skeleton DB entry matching _init_empty_db_from_publishedfileids."""
    return {"url": f"https://steamcommunity.com/sharedfiles/filedetails/?id={pfid}"}


def _make_database(*pfids: str) -> dict[str, Any]:
    """Build a database dict with skeleton entries for the given pfids."""
    return {"version": 0, "database": {p: _skeleton(p) for p in pfids}}


class TestProcessModDetails:
    """_process_mod_details resolves dependencies from raw API details."""

    def test_resolves_known_child(self, dq: DynamicQuery) -> None:
        details = [_make_mod("111", "Parent", children=["222"])]
        db: dict[str, Any] = {
            "database": {
                "222": {
                    "steamName": "Child Mod",
                    "url": "https://steamcommunity.com/sharedfiles/filedetails/?id=222",
                }
            }
        }
        dq._process_mod_details(details, db)
        assert "222" in db["database"]["111"]["dependencies"]
        assert db["database"]["111"]["dependencies"]["222"][0] == "Child Mod"

    def test_filters_unpublished_from_missing(self, dq: DynamicQuery) -> None:
        details = [_make_mod("111", "Parent", children=["222"])]
        db: dict[str, Any] = {"database": {"222": {"unpublished": True}}}
        missing = dq._process_mod_details(details, db)
        assert "222" not in missing


class TestCreateSteamDbCaching:
    """create_steam_db uses cached re-processing instead of a redundant full re-query."""

    def _setup_api(
        self, dq: DynamicQuery, mods: dict[str, dict[str, Any]]
    ) -> list[list[str]]:
        """Configure mock API and return a list that tracks which pfids were queried."""
        queried_batches: list[list[str]] = []

        def mock_call(**kwargs: Any) -> dict[str, Any]:
            # __initialize_webapi calls GetServerInfo first
            if kwargs.get("method_path") == "ISteamWebAPIUtil.GetServerInfo":
                return {"servertime": 1}
            pfids = kwargs.get("publishedfileids", [])
            queried_batches.append(list(pfids))
            details = [mods[p] for p in pfids if p in mods]
            return {"response": {"publishedfiledetails": details}}

        dq.api.call.side_effect = mock_call  # type: ignore[attr-defined]
        return queried_batches

    def test_no_redundant_full_requery(self, dq: DynamicQuery) -> None:
        """A depends on C (missing). Should query [A,B] then [C], not [A,B] again."""
        mods = {
            "A": _make_mod("A", "Mod A", children=["C"]),
            "B": _make_mod("B", "Mod B"),
            "C": _make_mod("C", "Mod C"),
        }
        batches = self._setup_api(dq, mods)
        dq.create_steam_db(
            database=_make_database("A", "B"), publishedfileids=["A", "B"]
        )

        all_queried = [pfid for batch in batches for pfid in batch]
        assert all_queried == ["A", "B", "C"]
        assert "C" in dq.database["database"]["A"]["dependencies"]
        assert dq.database["database"]["A"]["dependencies"]["C"][0] == "Mod C"

    # jscpd:ignore-start
    # jscpd:ignore-end
