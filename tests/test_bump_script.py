"""scripts/bump_version.sh: prepares a release pull request's two files."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = "custom_components/compact_gps_tracker/manifest.json"


def test_bump_dates_the_changelog_and_moves_the_links(tmp_path: Path) -> None:
    """On the repository's own changelog, so its links stay ones the script reads."""
    for name in ("scripts/bump_version.sh", MANIFEST, "CHANGELOG.md"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    result = subprocess.run(
        [str(tmp_path / "scripts/bump_version.sh"), "99.0.0", "2099-01-02"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads((tmp_path / MANIFEST).read_text())["version"] == "99.0.0"
    changelog = (tmp_path / "CHANGELOG.md").read_text()
    assert "## [Unreleased]\n\n## [99.0.0] - 2099-01-02\n" in changelog
    assert "/compare/99.0.0...dev\n[99.0.0]: " in changelog
