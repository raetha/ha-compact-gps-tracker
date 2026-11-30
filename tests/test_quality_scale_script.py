"""scripts/check_quality_scale.py: the file against core's rules, the tier against the file."""

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_quality_scale.py"
spec = importlib.util.spec_from_file_location("check_quality_scale", SCRIPT)
assert spec is not None and spec.loader is not None
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def core_source(rules: dict[str, str]) -> str:
    """A stand-in for core's quality_scale.py with these rules (name -> tier)."""
    return "\n".join(
        f'    Rule(\n        "{name}", ScaledQualityScaleTiers.{tier.upper()}\n    ),'
        for name, tier in rules.items()
    )


@pytest.fixture
def ours() -> dict[str, tuple[str, bool]]:
    return check.our_rules(check.QUALITY_SCALE_YAML.read_text(encoding="utf-8"))


def test_every_rule_has_a_status_and_a_reason_where_needed(ours) -> None:
    assert ours
    for name, (status, has_comment) in ours.items():
        assert status in check.STATUSES, name
        assert status == "done" or has_comment, name


def test_the_declared_tier_is_the_one_the_rules_support(ours) -> None:
    core = {name: "platinum" for name in ours}
    manifest = json.loads(check.MANIFEST.read_text(encoding="utf-8"))
    assert check.earned_tier(core, ours) == manifest["quality_scale"]


def test_a_rule_left_todo_lowers_the_tier(ours) -> None:
    tiers = dict.fromkeys(ours, "bronze")
    tiers["strict-typing"] = "platinum"
    tiers["devices"] = "gold"
    ours = {**ours, "devices": ("todo", True)}
    assert check.earned_tier(tiers, ours) == "silver"


def test_a_new_rule_in_core_fails(tmp_path, monkeypatch, capsys, ours) -> None:
    rules = dict.fromkeys(ours, "bronze") | {f"extra-{i}": "gold" for i in range(40)}
    source = tmp_path / "quality_scale.py"
    source.write_text(core_source(rules), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["check", str(source)])
    assert check.main() == 1
    assert "missing rule: extra-0 (gold)" in capsys.readouterr().out
