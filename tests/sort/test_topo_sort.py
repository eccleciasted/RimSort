from unittest.mock import MagicMock, patch

import pytest
from toposort import CircularDependencyError

from app.sort.topo_sort import do_topo_sort
from tests.sort.conftest import (
    make_listed_mod,
)


class TestDoTopoSort:
    def test_linear_chain(self) -> None:
        """A -> B -> C produces dependencies-first ordering."""
        mods = {
            "/mods/a": make_listed_mod("/mods/a", name="A", package_id="mod.a"),
            "/mods/b": make_listed_mod("/mods/b", name="B", package_id="mod.b"),
            "/mods/c": make_listed_mod("/mods/c", name="C", package_id="mod.c"),
        }
        graph: dict[str, set[str]] = {
            "mod.a": {"mod.b"},
            "mod.b": {"mod.c"},
            "mod.c": set(),
        }
        result = do_topo_sort(graph, {"/mods/a", "/mods/b", "/mods/c"}, mods)
        assert result.index("/mods/c") < result.index("/mods/b")
        assert result.index("/mods/b") < result.index("/mods/a")

    @patch("app.sort.topo_sort.show_warning")
    def test_circular_dependency_raises(self, mock_warning: MagicMock) -> None:
        mods = {
            "/mods/a": make_listed_mod("/mods/a", name="A", package_id="mod.a"),
            "/mods/b": make_listed_mod("/mods/b", name="B", package_id="mod.b"),
        }
        graph: dict[str, set[str]] = {"mod.a": {"mod.b"}, "mod.b": {"mod.a"}}
        with pytest.raises(CircularDependencyError):
            do_topo_sort(graph, {"/mods/a", "/mods/b"}, mods)
        mock_warning.assert_called_once()


class TestTopoSortEdgeCases:
    def test_wide_graph_alphabetical_tiebreak(self) -> None:
        """10 independent mods at the same level sort alphabetically."""
        names = [
            "Jester",
            "Apple",
            "Banana",
            "Fox",
            "Eagle",
            "Cherry",
            "Dog",
            "Grape",
            "Hippo",
            "Ice",
        ]
        mods = {}
        graph: dict[str, set[str]] = {}
        active = set()
        for i, name in enumerate(names):
            path = f"/mods/{i}"
            pid = f"mod.{i}"
            mods[path] = make_listed_mod(path, name=name, package_id=pid)
            graph[pid] = set()
            active.add(path)

        result = do_topo_sort(graph, active, mods)
        result_names = [mods[p].name for p in result]
        assert result_names == sorted(names, key=str.lower)
