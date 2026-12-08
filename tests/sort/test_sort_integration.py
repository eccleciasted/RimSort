"""Integration tests: compile() → Sorter → sorted paths pipeline."""

import sys
from collections.abc import Mapping
from unittest.mock import MagicMock, patch

if "steamworks" not in sys.modules:
    sys.modules["steamworks"] = MagicMock()

from app.controllers.sort_controller import Sorter
from app.models.metadata.metadata_structure import (
    CaseInsensitiveSet,
    CaseInsensitiveStr,
    CompiledDependencyData,
    DependencyMod,
    ListedMod,
    Rules,
)
from app.utils.constants import SortMethod
from tests.sort.conftest import make_listed_mod


def _pipeline(
    mods: Mapping[str, ListedMod],
    active_paths: set[str] | None = None,
    sort_method: SortMethod = SortMethod.TOPOLOGICAL,
    use_moddependencies_as_loadTheseBefore: bool = False,
) -> tuple[bool, list[str]]:
    """Full pipeline helper: compile → Sorter → sort."""
    if active_paths is None:
        active_paths = set(mods.keys())
    compiled = CompiledDependencyData.build(
        mods, use_moddependencies_as_loadTheseBefore
    )
    sorter = Sorter(sort_method, compiled, mods, active_paths)
    return sorter.sort()


class TestBasicPipeline:
    def test_chain_of_three(self) -> None:
        """A→B→C produces C, B, A ordering."""
        mods = {
            "/mods/a": make_listed_mod(
                "/mods/a", name="A", package_id="mod.a", load_after={"mod.b"}
            ),
            "/mods/b": make_listed_mod(
                "/mods/b", name="B", package_id="mod.b", load_after={"mod.c"}
            ),
            "/mods/c": make_listed_mod("/mods/c", name="C", package_id="mod.c"),
        }
        success, result = _pipeline(mods)
        assert success
        assert result.index("/mods/c") < result.index("/mods/b")
        assert result.index("/mods/b") < result.index("/mods/a")


class TestConflictResolutionPipeline:
    def test_explicit_wins_over_inferred_produces_valid_sort(self) -> None:
        """Explicit A→B + inferred B→A: inferred dropped, sort succeeds without cycle."""
        mod_a = make_listed_mod(
            "/mods/a", name="A", package_id="mod.a", load_after={"mod.b"}
        )
        mod_b = make_listed_mod("/mods/b", name="B", package_id="mod.b")
        mod_b.about_rules.dependencies[CaseInsensitiveStr("mod.a")] = DependencyMod(
            package_id=CaseInsensitiveStr("mod.a")
        )

        mods: dict[str, ListedMod] = {"/mods/a": mod_a, "/mods/b": mod_b}
        success, result = _pipeline(mods, use_moddependencies_as_loadTheseBefore=True)

        assert success
        assert result.index("/mods/b") < result.index("/mods/a")


class TestUserRulesOverride:
    def test_user_load_after_overrides_about_load_before(self) -> None:
        """User says A loads after B, even though about.xml says A loads before B.
        Creates contradiction → cycle → sort fails."""
        mod_a = make_listed_mod(
            "/mods/a", name="A", package_id="mod.a", load_before={"mod.b"}
        )
        mod_a.user_rules = Rules(
            load_after=CaseInsensitiveSet([CaseInsensitiveStr("mod.b")])
        )
        mod_b = make_listed_mod("/mods/b", name="B", package_id="mod.b")

        mods: dict[str, ListedMod] = {"/mods/a": mod_a, "/mods/b": mod_b}

        with patch("app.sort.topo_sort.show_warning"):
            success, _ = _pipeline(mods)
        assert not success

    def test_user_load_first_promotes_to_tier_one(self) -> None:
        """User marking a mod as load_first should place it in tier one."""
        mod_a = make_listed_mod("/mods/a", name="A", package_id="mod.a")
        mod_a.user_rules = Rules(load_first=True)
        mod_b = make_listed_mod("/mods/b", name="B", package_id="mod.b")
        mod_c = make_listed_mod("/mods/c", name="C", package_id="mod.c")

        mods: dict[str, ListedMod] = {
            "/mods/a": mod_a,
            "/mods/b": mod_b,
            "/mods/c": mod_c,
        }
        success, result = _pipeline(mods)
        assert success
        # load_first mod should appear before all others
        assert result.index("/mods/a") < result.index("/mods/b")
        assert result.index("/mods/a") < result.index("/mods/c")


class TestEdgeCases:
    def test_case_insensitive_package_ids_in_rules(self) -> None:
        """load_after with different casing still creates correct edge."""
        mods = {
            "/mods/a": make_listed_mod(
                "/mods/a",
                name="Alpha",
                package_id="Mod.Alpha",
                load_after={"MOD.BETA"},
            ),
            "/mods/b": make_listed_mod("/mods/b", name="Beta", package_id="mod.beta"),
        }
        success, result = _pipeline(mods)
        assert success
        assert result.index("/mods/b") < result.index("/mods/a")


class TestSadPaths:
    def test_two_mod_cycle_returns_false(self) -> None:
        """A↔B cycle through full pipeline → sort returns (False, [])."""
        mods = {
            "/mods/a": make_listed_mod(
                "/mods/a", name="A", package_id="mod.a", load_after={"mod.b"}
            ),
            "/mods/b": make_listed_mod(
                "/mods/b", name="B", package_id="mod.b", load_after={"mod.a"}
            ),
        }
        with patch("app.sort.topo_sort.show_warning"):
            success, result = _pipeline(mods)
        assert not success
        assert result == []

    def test_listed_mod_without_package_id_skipped(self) -> None:
        """Non-AboutXmlMod entries in metadata are silently skipped."""
        from pathlib import Path

        from app.models.metadata.metadata_structure import ListedMod as BaseListed

        invalid_mod = BaseListed()
        invalid_mod.mod_path = Path("/mods/invalid")
        mods: dict[str, ListedMod] = {
            "/mods/a": make_listed_mod("/mods/a", name="A", package_id="mod.a"),
            "/mods/invalid": invalid_mod,
        }
        success, result = _pipeline(mods, active_paths={"/mods/a", "/mods/invalid"})
        assert success
        assert "/mods/a" in result
        assert "/mods/invalid" not in result


class TestRealisticScale:
    def _generate_mod_set(
        self, count: int, chain_depth: int = 0
    ) -> tuple[dict[str, ListedMod], set[str]]:
        """Generate a set of mods with optional dependency chain."""
        mods: dict[str, ListedMod] = {}
        for i in range(count):
            load_after: set[str] | None = None
            if 0 < i < chain_depth:
                load_after = {f"mod.{i - 1:04d}"}
            mods[f"/mods/{i:04d}"] = make_listed_mod(
                f"/mods/{i:04d}",
                name=f"Mod {i:04d}",
                package_id=f"mod.{i:04d}",
                load_after=load_after,
            )
        return mods, set(mods.keys())

    def test_300_mods_with_chain(self) -> None:
        """300 mods with a 50-deep dependency chain sort correctly."""
        mods, _ = self._generate_mod_set(300, chain_depth=50)
        success, result = _pipeline(mods)
        assert success
        assert len(result) == 300
        for i in range(1, 50):
            assert result.index(f"/mods/{i - 1:04d}") < result.index(f"/mods/{i:04d}")
