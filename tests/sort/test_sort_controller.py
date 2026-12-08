from app.controllers.sort_controller import Sorter
from app.models.metadata.metadata_structure import (
    CompiledDependencyData,
)
from app.utils.constants import SortMethod
from tests.sort.conftest import make_listed_mod


def _build_compiled(
    deps: dict[str, set[str]] | None = None,
    rev_deps: dict[str, set[str]] | None = None,
    tier_zero: set[str] | None = None,
    tier_one: set[str] | None = None,
    tier_three: set[str] | None = None,
) -> CompiledDependencyData:
    return CompiledDependencyData(
        deps_graph=deps or {},
        rev_deps_graph=rev_deps or {},
        tier_zero_mods=tier_zero or set(),
        tier_one_mods=tier_one or set(),
        tier_three_mods=tier_three or set(),
    )


class TestSorterBasic:
    def test_topological_sort_simple(self) -> None:
        mods = {
            "/mods/a": make_listed_mod("/mods/a", name="A", package_id="mod.a"),
            "/mods/b": make_listed_mod("/mods/b", name="B", package_id="mod.b"),
        }
        compiled = _build_compiled(deps={"mod.a": {"mod.b"}, "mod.b": set()})
        sorter = Sorter(
            sort_method=SortMethod.TOPOLOGICAL,
            compiled_data=compiled,
            mods_metadata=mods,
            active_mod_paths={"/mods/a", "/mods/b"},
        )
        success, result = sorter.sort()
        assert success
        assert result.index("/mods/b") < result.index("/mods/a")


class TestSorterTierOrdering:
    def test_tier_one_after_zero_before_two(self) -> None:
        mods = {
            "/mods/core": make_listed_mod(
                "/mods/core", name="Core", package_id="ludeon.rimworld"
            ),
            "/mods/fw": make_listed_mod(
                "/mods/fw", name="Framework", package_id="author.framework"
            ),
            "/mods/regular": make_listed_mod(
                "/mods/regular", name="Regular", package_id="author.regular"
            ),
        }
        compiled = _build_compiled(
            deps={
                "ludeon.rimworld": set(),
                "author.framework": set(),
                "author.regular": set(),
            },
            tier_zero={"ludeon.rimworld"},
            tier_one={"author.framework"},
        )
        sorter = Sorter(
            SortMethod.TOPOLOGICAL,
            compiled,
            mods,
            {"/mods/core", "/mods/fw", "/mods/regular"},
        )
        success, result = sorter.sort()
        assert success
        assert result.index("/mods/core") < result.index("/mods/fw")
        assert result.index("/mods/fw") < result.index("/mods/regular")

    def test_tier_one_transitive_deps_included(self) -> None:
        """Dependencies of tier one mods are pulled into tier one."""
        mods = {
            "/mods/fw": make_listed_mod(
                "/mods/fw", name="Framework", package_id="unlimitedhugs.hugslib"
            ),
            "/mods/dep": make_listed_mod(
                "/mods/dep", name="HugsDep", package_id="some.hugslib.dep"
            ),
            "/mods/regular": make_listed_mod(
                "/mods/regular", name="Regular", package_id="author.regular"
            ),
        }
        compiled = _build_compiled(
            deps={
                "unlimitedhugs.hugslib": {"some.hugslib.dep"},
                "some.hugslib.dep": set(),
                "author.regular": set(),
            },
            tier_one={"unlimitedhugs.hugslib"},
        )
        sorter = Sorter(
            SortMethod.TOPOLOGICAL,
            compiled,
            mods,
            {"/mods/fw", "/mods/dep", "/mods/regular"},
        )
        success, result = sorter.sort()
        assert success
        assert result.index("/mods/dep") < result.index("/mods/regular")
        assert result.index("/mods/fw") < result.index("/mods/regular")

    def test_reverse_deps_pulled_into_tier_three(self) -> None:
        """Mods that depend on tier three mods (via reverse graph) are also tier three."""
        mods = {
            "/mods/rocket": make_listed_mod(
                "/mods/rocket", name="RocketMan", package_id="krkr.rocketman"
            ),
            "/mods/addon": make_listed_mod(
                "/mods/addon", name="RocketAddon", package_id="rocket.addon"
            ),
            "/mods/regular": make_listed_mod(
                "/mods/regular", name="Regular", package_id="author.regular"
            ),
        }
        compiled = _build_compiled(
            deps={
                "krkr.rocketman": set(),
                "rocket.addon": {"krkr.rocketman"},
                "author.regular": set(),
            },
            rev_deps={"krkr.rocketman": {"rocket.addon"}, "rocket.addon": set()},
            tier_three={"krkr.rocketman"},
        )
        sorter = Sorter(
            SortMethod.TOPOLOGICAL,
            compiled,
            mods,
            {"/mods/rocket", "/mods/addon", "/mods/regular"},
        )
        success, result = sorter.sort()
        assert success
        assert result.index("/mods/regular") < result.index("/mods/rocket")
        assert result.index("/mods/regular") < result.index("/mods/addon")


class TestSorterActiveOnlyFiltering:
    def test_inactive_cycle_does_not_cause_error(self) -> None:
        """A cycle among inactive mods must not raise CircularDependencyError."""
        mods = {
            "/mods/a": make_listed_mod("/mods/a", name="A", package_id="mod.a"),
            "/mods/x": make_listed_mod("/mods/x", name="X", package_id="mod.x"),
            "/mods/y": make_listed_mod("/mods/y", name="Y", package_id="mod.y"),
        }
        compiled = _build_compiled(
            deps={
                "mod.a": set(),
                "mod.x": {"mod.y"},
                "mod.y": {"mod.x"},
            },
        )
        sorter = Sorter(SortMethod.TOPOLOGICAL, compiled, mods, {"/mods/a"})
        success, result = sorter.sort()
        assert success
        assert result == ["/mods/a"]


class TestCrossTierInteractions:
    def test_tier_one_dep_pulled_from_tier_two(self) -> None:
        """A mod that is a dependency of a tier-one mod gets pulled into tier one."""
        mods = {
            "/mods/fw": make_listed_mod(
                "/mods/fw", name="Framework", package_id="author.framework"
            ),
            "/mods/lib": make_listed_mod(
                "/mods/lib", name="Library", package_id="author.lib"
            ),
            "/mods/reg": make_listed_mod(
                "/mods/reg", name="Regular", package_id="author.regular"
            ),
        }
        compiled = _build_compiled(
            deps={
                "author.framework": {"author.lib"},
                "author.lib": set(),
                "author.regular": set(),
            },
            tier_one={"author.framework"},
        )
        sorter = Sorter(
            SortMethod.TOPOLOGICAL,
            compiled,
            mods,
            {"/mods/fw", "/mods/lib", "/mods/reg"},
        )
        success, result = sorter.sort()
        assert success
        assert result.index("/mods/lib") < result.index("/mods/reg")
        assert result.index("/mods/fw") < result.index("/mods/reg")


class TestSorterRegressions:
    def test_output_has_no_duplicates(self) -> None:
        """Even if a mod appears in multiple tier graphs, output has no duplicates."""
        mods = {
            "/mods/a": make_listed_mod("/mods/a", name="A", package_id="mod.a"),
            "/mods/b": make_listed_mod("/mods/b", name="B", package_id="mod.b"),
        }
        compiled = _build_compiled(
            deps={"mod.a": set(), "mod.b": set()},
            tier_one={"mod.a"},
            tier_three={"mod.a"},
        )
        sorter = Sorter(SortMethod.TOPOLOGICAL, compiled, mods, {"/mods/a", "/mods/b"})
        success, result = sorter.sort()
        assert success
        assert len(result) == len(set(result))

    def test_reverse_deps_cycle_does_not_crash_tier_three(self) -> None:
        """Regression test for #2042: circular reverse deps in tier three expansion."""
        paths_and_ids = [
            ("alpha", "mod.alpha"),
            ("beta", "mod.beta"),
            ("gamma", "mod.gamma"),
        ]
        mods = {
            f"/mods/{name}": make_listed_mod(
                f"/mods/{name}", name=name.title(), package_id=pid
            )
            for name, pid in paths_and_ids
        }
        compiled = _build_compiled(
            deps={pid: set() for _, pid in paths_and_ids},
            rev_deps={
                "mod.alpha": {"mod.beta"},
                "mod.beta": {"mod.alpha"},
                "mod.gamma": set(),
            },
            tier_three={"mod.alpha"},
        )
        sorter = Sorter(
            SortMethod.TOPOLOGICAL,
            compiled,
            mods,
            {"/mods/alpha", "/mods/beta", "/mods/gamma"},
        )
        success, result = sorter.sort()
        assert success
        assert len(result) == 3
