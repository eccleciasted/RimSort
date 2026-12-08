"""Tests for ByVersion non-additive override behavior in create_base_rules.

When ``prefer_versioned=True`` (the default) and a ByVersion key matches the
target RimWorld version, the versioned values REPLACE (not extend) the
corresponding base values.  ``forceLoad*`` keys are always applied on top.
"""

from typing import Any

import pytest

from app.models.metadata.metadata_factory import create_base_rules


@pytest.fixture
def mod_data_with_both_base_and_versioned() -> dict[str, Any]:
    """Mod with base loadAfter AND a matching loadAfterByVersion."""
    return {
        "loadAfter": {"li": ["base.mod.a", "base.mod.b"]},
        "loadAfterByVersion": {
            "v1.5": {"li": ["versioned.mod.c"]},
        },
        "loadBefore": {"li": ["base.before.a"]},
        "loadBeforeByVersion": {
            "v1.5": {"li": ["versioned.before.b"]},
        },
        "incompatibleWith": {"li": ["base.incompat.a"]},
        "incompatibleWithByVersion": {
            "v1.5": {"li": ["versioned.incompat.b"]},
        },
        "modDependencies": {
            "li": [{"packageId": "base.dep.a", "displayName": "Base Dep A"}]
        },
        "modDependenciesByVersion": {
            "v1.5": {
                "li": [
                    {"packageId": "versioned.dep.b", "displayName": "Versioned Dep B"}
                ]
            },
        },
    }


# ── prefer_versioned=False ────────────────────────────────────────────


def test_byversion_off_uses_only_base(
    mod_data_with_both_base_and_versioned: dict[str, Any],
) -> None:
    """When prefer_versioned is False, ByVersion tags are ignored entirely."""
    rules = create_base_rules(
        mod_data_with_both_base_and_versioned,
        target_version="1.5.1234",
        prefer_versioned=False,
    )
    assert "base.mod.a" in rules.load_after
    assert "base.mod.b" in rules.load_after
    assert "versioned.mod.c" not in rules.load_after
    assert "base.before.a" in rules.load_before
    assert "versioned.before.b" not in rules.load_before


# ── prefer_versioned=True (default) — version matches ─────────────────


@pytest.mark.parametrize(
    ("target_version", "version_key"),
    [("1.5.1234", "v1.5"), ("1.7.4976 rev1043", "v1.7")],
)
def test_byversion_on_suppresses_base_when_version_matches(
    mod_data_with_both_base_and_versioned: dict[str, Any],
    target_version: str,
    version_key: str,
) -> None:
    """When prefer_versioned is True and version matches, use ONLY versioned, suppress base."""
    versioned = mod_data_with_both_base_and_versioned["loadAfterByVersion"]
    versioned[version_key] = versioned.pop("v1.5")
    rules = create_base_rules(
        mod_data_with_both_base_and_versioned,
        target_version=target_version,
        prefer_versioned=True,
    )
    # Versioned should be present
    assert "versioned.mod.c" in rules.load_after
    # Base should be suppressed
    assert "base.mod.a" not in rules.load_after
    assert "base.mod.b" not in rules.load_after


# ── Empty versioned key ───────────────────────────────────────────────


def test_byversion_on_empty_dependencies_suppresses_base() -> None:
    """Empty modDependenciesByVersion version means no deps for that version."""
    mod_data = {
        "modDependencies": {
            "li": [{"packageId": "base.dep.a", "displayName": "Base Dep A"}]
        },
        "modDependenciesByVersion": {
            "v1.5": {},  # Empty
        },
    }
    rules = create_base_rules(
        mod_data, target_version="1.5.1234", prefer_versioned=True
    )
    assert len(rules.dependencies) == 0


# ── No matching version — falls back to base ─────────────────────────


@pytest.mark.parametrize(
    ("target_version", "older_key"),
    [("1.5.1234", "v1.4"), ("1.7.4976 rev1043", "v1.6")],
)
def test_byversion_on_no_matching_version_falls_back_to_base(
    target_version: str,
    older_key: str,
) -> None:
    """No matching entry falls back to base, never another version's metadata."""
    mod_data = {
        "loadAfter": {"li": ["base.mod.a"]},
        "loadAfterByVersion": {
            older_key: {"li": ["old.version.mod"]},
        },
    }
    rules = create_base_rules(
        mod_data, target_version=target_version, prefer_versioned=True
    )
    assert "base.mod.a" in rules.load_after
    assert "old.version.mod" not in rules.load_after


# ── forceLoad always applied ──────────────────────────────────────────


def test_byversion_force_load_always_applied() -> None:
    """forceLoadAfter/forceLoadBefore are always applied regardless of prefer_versioned."""
    mod_data = {
        "loadAfter": {"li": ["base.mod.a"]},
        "loadAfterByVersion": {
            "v1.5": {"li": ["versioned.mod.c"]},
        },
        "forceLoadAfter": {"li": ["force.mod.x"]},
    }
    rules = create_base_rules(
        mod_data, target_version="1.5.1234", prefer_versioned=True
    )
    assert "versioned.mod.c" in rules.load_after
    assert "force.mod.x" in rules.load_after
    assert "base.mod.a" not in rules.load_after


# ── Default parameter — backward compatibility ───────────────────────


# ── Multi-version keys ───────────────────────────────────────────────


def test_byversion_multi_version_keys_only_matching() -> None:
    """When multiple version keys exist, only the matching one is used."""
    mod_data = {
        "loadAfter": {"li": ["base.mod.a"]},
        "loadAfterByVersion": {
            "v1.4": {"li": ["old.mod"]},
            "v1.5": {"li": ["current.mod"]},
        },
    }
    rules = create_base_rules(
        mod_data, target_version="1.5.1234", prefer_versioned=True
    )
    assert "current.mod" in rules.load_after
    assert "old.mod" not in rules.load_after
    assert "base.mod.a" not in rules.load_after


# ── Missing packageId sentinel ───────────────────────────────────────


def test_missing_packageid_gets_sentinel() -> None:
    """Mods with missing packageId get the sentinel value, not marked invalid."""
    from app.models.metadata.metadata_factory import create_about_mod
    from app.utils.constants import DEFAULT_MISSING_PACKAGEID

    mod_data = {
        "name": "Test Mod Without PackageId",
    }
    _valid, mod = create_about_mod(mod_data, target_version="1.5.1234")
    assert mod.package_id == DEFAULT_MISSING_PACKAGEID
    assert mod.valid is True
