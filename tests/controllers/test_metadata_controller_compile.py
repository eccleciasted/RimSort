import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Ensure steamworks can be imported even without the native binary
if "steamworks" not in sys.modules:
    sys.modules["steamworks"] = MagicMock()

from app.models.metadata.metadata_structure import (
    AboutXmlMod,
    BaseRules,
    CaseInsensitiveSet,
    CaseInsensitiveStr,
    CompiledDependencyData,
    DependencyMod,
    ListedMod,
    Rules,
)


def _make_mod(
    package_id: str,
    path: str,
    load_after: list[str] | None = None,
    load_before: list[str] | None = None,
    load_first: bool = False,
    load_last: bool = False,
    incompatible_with: list[str] | None = None,
) -> AboutXmlMod:
    """Helper to create a test mod with specified rules."""
    mod = AboutXmlMod()
    mod.package_id = CaseInsensitiveStr(package_id)
    mod.mod_path = Path(path)
    mod.about_rules = BaseRules(
        load_after=CaseInsensitiveSet(load_after or []),
        load_before=CaseInsensitiveSet(load_before or []),
        incompatible_with=CaseInsensitiveSet(incompatible_with or []),
    )
    mod.community_rules = Rules(load_first=load_first, load_last=load_last)
    mod.user_rules = Rules()
    return mod


def _compile(mods: dict[str, ListedMod], **kwargs: bool) -> CompiledDependencyData:
    """Shorthand for CompiledDependencyData.build."""
    return CompiledDependencyData.build(mods, **kwargs)


@pytest.fixture
def two_mods_load_after() -> dict[str, ListedMod]:
    """mod.a loads after mod.b."""
    return {
        "/mods/a": _make_mod("mod.a", "/mods/a", load_after=["mod.b"]),
        "/mods/b": _make_mod("mod.b", "/mods/b"),
    }


def test_compile_forward_and_reverse_deps_from_load_after(
    two_mods_load_after: dict[str, ListedMod],
) -> None:
    """load_after creates forward dep and reverse dep entries."""
    compiled = _compile(two_mods_load_after)
    assert "mod.b" in compiled.deps_graph.get("mod.a", set())
    assert "mod.a" in compiled.rev_deps_graph.get("mod.b", set())


def test_compile_tier_classification() -> None:
    mods: dict[str, ListedMod] = {
        "/mods/fw": _make_mod("my.framework", "/mods/fw", load_first=True),
        "/mods/bot": _make_mod("my.bottom", "/mods/bot", load_last=True),
        "/mods/reg": _make_mod("my.regular", "/mods/reg"),
    }
    compiled = _compile(mods)

    assert "my.framework" in compiled.tier_one_mods
    assert "my.bottom" in compiled.tier_three_mods
    assert "my.regular" not in compiled.tier_one_mods
    assert "my.regular" not in compiled.tier_three_mods


def test_compile_incompatibility_is_bidirectional() -> None:
    """When mod.a declares incompatibility with mod.b, mod.b also gets mod.a."""
    mods: dict[str, ListedMod] = {
        "/mods/a": _make_mod("mod.a", "/mods/a", incompatible_with=["mod.b"]),
        "/mods/b": _make_mod("mod.b", "/mods/b"),
    }
    compiled = _compile(mods)

    assert "mod.b" in compiled.incompatibilities.get("mod.a", set())
    assert "mod.a" in compiled.incompatibilities.get("mod.b", set())


def _make_dep_mods() -> dict[str, ListedMod]:
    """Create a fresh pair of mods where mod.a depends on mod.b."""
    mod_a = _make_mod("mod.a", "/mods/a")
    mod_a.about_rules.dependencies[CaseInsensitiveStr("mod.b")] = DependencyMod(
        package_id=CaseInsensitiveStr("mod.b")
    )
    return {"/mods/a": mod_a, "/mods/b": _make_mod("mod.b", "/mods/b")}


def test_compile_deps_as_load_order_off() -> None:
    """use_moddependencies_as_loadTheseBefore=False (default) does not create load edges."""
    compiled = _compile(_make_dep_mods(), use_moddependencies_as_loadTheseBefore=False)
    assert "mod.b" not in compiled.deps_graph.get("mod.a", set())


# --- Conflict resolution tests ---


def test_compile_explicit_wins_over_conflicting_inferred() -> None:
    """Explicit rule A->B blocks inferred B->A from creating a cycle.

    mod.a has explicit load_after mod.b (A loads after B, so A -> B edge).
    mod.b has dependency on mod.a (inferred: B loads after A, so B -> A edge).
    The inferred edge conflicts — it would create a cycle. It gets dropped.
    """
    mod_a = _make_mod("mod.a", "/mods/a", load_after=["mod.b"])
    mod_b = _make_mod("mod.b", "/mods/b")
    mod_b.about_rules.dependencies[CaseInsensitiveStr("mod.a")] = DependencyMod(
        package_id=CaseInsensitiveStr("mod.a")
    )
    mods: dict[str, ListedMod] = {"/mods/a": mod_a, "/mods/b": mod_b}
    compiled = _compile(mods, use_moddependencies_as_loadTheseBefore=True)

    # Explicit: mod.a depends on mod.b (mod.a -> mod.b edge)
    assert "mod.b" in compiled.deps_graph.get("mod.a", set())
    # Inferred: mod.b depends on mod.a would conflict — should be dropped
    assert "mod.a" not in compiled.deps_graph.get("mod.b", set())


def test_compile_self_referencing_load_after() -> None:
    """A mod with load_after referencing itself → self-edge in graph."""
    mods: dict[str, ListedMod] = {
        "/mods/a": _make_mod("mod.a", "/mods/a", load_after=["mod.a"]),
    }
    compiled = _compile(mods)
    assert "mod.a" in compiled.deps_graph.get("mod.a", set())


# --- Alternative package ID tests ---


def _make_alt_dep_mods() -> dict[str, ListedMod]:
    """Create mods where mod.a depends on mod.primary with mod.alt as alternative.

    mod.primary is NOT in the returned dict — only mod.a and mod.alt are present.
    """
    mod_a = _make_mod("mod.a", "/mods/a")
    dep = DependencyMod(package_id=CaseInsensitiveStr("mod.primary"))
    dep.alternative_package_ids = {CaseInsensitiveStr("mod.alt")}
    mod_a.about_rules.dependencies[CaseInsensitiveStr("mod.primary")] = dep
    mod_alt = _make_mod("mod.alt", "/mods/alt")
    return {"/mods/a": mod_a, "/mods/alt": mod_alt}


def test_compile_alternative_package_id_used_when_primary_absent() -> None:
    """When primary dep is absent but an alternative is present, create the inferred edge."""
    compiled = _compile(
        _make_alt_dep_mods(),
        use_moddependencies_as_loadTheseBefore=True,
        use_alternative_package_ids=True,
    )
    assert "mod.alt" in compiled.deps_graph.get("mod.a", set())


def test_compile_primary_preferred_over_alternative() -> None:
    """When both primary and alternative are present, use the primary."""
    mod_a = _make_mod("mod.a", "/mods/a")
    dep = DependencyMod(package_id=CaseInsensitiveStr("mod.primary"))
    dep.alternative_package_ids = {CaseInsensitiveStr("mod.alt")}
    mod_a.about_rules.dependencies[CaseInsensitiveStr("mod.primary")] = dep
    mod_primary = _make_mod("mod.primary", "/mods/primary")
    mod_alt = _make_mod("mod.alt", "/mods/alt")
    mods: dict[str, ListedMod] = {
        "/mods/a": mod_a,
        "/mods/primary": mod_primary,
        "/mods/alt": mod_alt,
    }
    compiled = _compile(
        mods,
        use_moddependencies_as_loadTheseBefore=True,
        use_alternative_package_ids=True,
    )
    assert "mod.primary" in compiled.deps_graph.get("mod.a", set())
    assert "mod.alt" not in compiled.deps_graph.get("mod.a", set())


# --- Tier exclusion tests ---


def test_compile_inferred_edges_skip_tier_one_source() -> None:
    """Inferred deps are not added when the source mod is tier-one."""
    mod_fw = _make_mod("mod.framework", "/mods/fw", load_first=True)
    mod_fw.about_rules.dependencies[CaseInsensitiveStr("mod.dep")] = DependencyMod(
        package_id=CaseInsensitiveStr("mod.dep")
    )
    mod_dep = _make_mod("mod.dep", "/mods/dep")
    mods: dict[str, ListedMod] = {"/mods/fw": mod_fw, "/mods/dep": mod_dep}
    compiled = _compile(mods, use_moddependencies_as_loadTheseBefore=True)
    assert "mod.dep" not in compiled.deps_graph.get("mod.framework", set())
