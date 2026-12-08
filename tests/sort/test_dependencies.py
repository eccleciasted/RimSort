from app.sort.dependencies import (
    extract_tier_subgraph,
    get_dependencies_recursive,
    get_reverse_dependencies_recursive,
)


class TestGetDependenciesRecursive:
    def test_diamond_dependency(self) -> None:
        graph: dict[str, set[str]] = {
            "mod_a": {"mod_b", "mod_c"},
            "mod_b": {"mod_d"},
            "mod_c": {"mod_d"},
            "mod_d": set(),
        }
        result = get_dependencies_recursive("mod_a", graph, set())
        assert result == {"mod_b", "mod_c", "mod_d"}

    def test_circular_dependency_terminates(self) -> None:
        graph: dict[str, set[str]] = {"mod_a": {"mod_b"}, "mod_b": {"mod_a"}}
        result = get_dependencies_recursive("mod_a", graph, set())
        assert result == {"mod_b", "mod_a"}


class TestGetReverseDependenciesRecursive:
    def test_transitive_reverse_deps(self) -> None:
        graph: dict[str, set[str]] = {
            "mod_a": {"mod_b"},
            "mod_b": {"mod_c"},
            "mod_c": set(),
        }
        result = get_reverse_dependencies_recursive("mod_a", graph, set())
        assert result == {"mod_b", "mod_c"}


class TestExtractTierSubgraph:
    def test_filters_to_tier_mods_only(self) -> None:
        full_graph = {
            "mod.a": {"mod.b", "mod.c"},
            "mod.b": {"mod.c"},
            "mod.c": set(),
            "mod.d": {"mod.a"},
        }
        tier_mods = {"mod.a", "mod.b"}
        result = extract_tier_subgraph(full_graph, tier_mods)
        assert result == {"mod.a": {"mod.b"}, "mod.b": set()}
