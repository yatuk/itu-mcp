"""The plugin folder serves Claude Code and Antigravity; its skill must name tools that exist."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from ninova_mcp.tool_registry import LOCAL_TOOL_NAMES
from ninova_mcp.toolsets import TOOLSETS

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin" / "itu-mcp"


def load(path: str) -> dict:
    return json.loads((PLUGIN / path).read_text(encoding="utf-8"))


class PluginBundleTests(unittest.TestCase):
    def test_both_manifests_carry_the_package_version(self) -> None:
        version = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)[1]
        for manifest in (".claude-plugin/plugin.json", ".antigravity-plugin/plugin.json"):
            self.assertEqual(load(manifest)["version"], version, manifest)

    def test_both_start_the_same_server_and_hold_no_password(self) -> None:
        claude, antigravity = load(".mcp.json")["mcpServers"]["itu"], load("mcp_config.json")["mcpServers"]["itu"]
        self.assertEqual((claude["command"], claude["args"]), (antigravity["command"], antigravity["args"]))
        self.assertNotIn("env", {**claude, **antigravity})
        self.assertNotIn("NINOVA_PASSWORD", (PLUGIN / "README.md").read_text(encoding="utf-8"))

    def test_antigravity_manifest_fits_its_schema(self) -> None:
        manifest = load(".antigravity-plugin/plugin.json")
        self.assertRegex(manifest["name"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
        self.assertLessEqual(len(manifest["suggestedPrompts"]), 3)
        self.assertLessEqual(len(manifest["description"]), 160)
        self.assertTrue((PLUGIN / manifest["logo"]).is_file())

    def test_the_skill_names_only_tools_that_exist(self) -> None:
        text = (PLUGIN / "skills" / "itu-student" / "SKILL.md").read_text(encoding="utf-8")
        prefixes = {name.split("_")[0] for name in LOCAL_TOOL_NAMES} - {"parttime"}
        named = {name for name in re.findall(r"`([a-z]+(?:_[a-z0-9]+)*)", text) if name.split("_")[0] in prefixes}
        # Words that share a prefix with a tool but are parameters or fields.
        named -= {"list", "estimate", "plan", "mail", "calendar"}
        self.assertGreater(len(named), 15)
        self.assertEqual(sorted(named - set(LOCAL_TOOL_NAMES) - set(TOOLSETS)), [])


if __name__ == "__main__":
    unittest.main()
