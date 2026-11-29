import json
from typing import Any

from support import ROOT


def _manifest_and_entry() -> tuple[dict[str, Any], dict[str, Any]]:
    manifest = json.loads((ROOT / "plugin" / ".claude-plugin" / "plugin.json").read_text())
    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    (entry,) = marketplace["plugins"]
    return manifest, entry


def test_the_marketplace_lists_the_plugin_its_manifest_names_from_its_folder() -> None:
    manifest, entry = _manifest_and_entry()
    assert (entry["name"], entry["source"]) == ("pgnify", "./plugin")
    assert manifest["name"] == "pgnify"


# Claude Code updates a plugin that sets a version only when the version changes.
def test_neither_the_manifest_nor_the_marketplace_entry_sets_a_version() -> None:
    manifest, entry = _manifest_and_entry()
    assert "version" not in manifest
    assert "version" not in entry
