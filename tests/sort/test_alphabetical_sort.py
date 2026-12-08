from app.sort.alphabetical_sort import do_alphabetical_sort
from tests.sort.conftest import (
    make_listed_mod,
)


class TestDoAlphabeticalSort:
    def test_transitive_deps_placed_before(self) -> None:
        mods = {
            "/mods/a": make_listed_mod("/mods/a", name="Alpha", package_id="mod.a"),
            "/mods/b": make_listed_mod("/mods/b", name="Beta", package_id="mod.b"),
            "/mods/c": make_listed_mod("/mods/c", name="Charlie", package_id="mod.c"),
        }
        graph: dict[str, set[str]] = {
            "mod.a": {"mod.b"},
            "mod.b": {"mod.c"},
            "mod.c": set(),
        }
        result = do_alphabetical_sort(graph, {"/mods/a", "/mods/b", "/mods/c"}, mods)
        assert result.index("/mods/c") < result.index("/mods/b")
        assert result.index("/mods/b") < result.index("/mods/a")

    def test_case_insensitive_sort(self) -> None:
        mods = {
            "/mods/upper": make_listed_mod(
                "/mods/upper", name="ZEBRA", package_id="mod.upper"
            ),
            "/mods/lower": make_listed_mod(
                "/mods/lower", name="alpha", package_id="mod.lower"
            ),
        }
        graph: dict[str, set[str]] = {"mod.upper": set(), "mod.lower": set()}
        result = do_alphabetical_sort(graph, {"/mods/upper", "/mods/lower"}, mods)
        assert result == ["/mods/lower", "/mods/upper"]
