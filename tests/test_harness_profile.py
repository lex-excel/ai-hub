"""Сверка живого профиля DSH с эталоном harness/desktop (T-0230)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import harness_profile  # noqa: E402


class HarnessProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write_json(self, path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")

    def write_plugin(self, root: Path, name: str, files: dict) -> None:
        base = root / name
        for rel, text in files.items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    @staticmethod
    def profile(deps: dict, bundles: list, **extra) -> dict:
        data = {
            "name": "dsh-profile-desktop",
            "private": True,
            "dependencies": deps,
            "dsh": {"profile": {"bundles": bundles}},
        }
        data.update(extra)
        return data

    def paths(self):
        reference = self.root / "harness" / "desktop" / "package.json"
        plugins = self.root / "plugins"
        dsh_home = self.root / "dsh"
        live_profile = dsh_home / "profiles" / "desktop"
        return reference, plugins, dsh_home, live_profile

    def test_merge_adds_new_reference_plugin_and_preserves_personal(self):
        reference, _plugins, _dsh, live_profile = self.paths()
        live = live_profile / "package.json"
        self.write_json(reference, self.profile({
            "@local/dsh-panel": "link:../../local-plugins/panel",
            "@local/dsh-new": "link:../../local-plugins/new-plugin",
        }, ["@deepseek-ai/dsh-base", "@local/dsh-panel", "@local/dsh-new"]))
        self.write_json(live, self.profile({
            "@local/dsh-panel": "link:%USERPROFILE%/.dsh/local-plugins/panel",
            "@local/dsh-personal": "link:%USERPROFILE%/.dsh/local-plugins/personal",
        }, ["@deepseek-ai/dsh-base", "@local/dsh-panel", "@local/dsh-personal"],
            personal={"theme": "dark"}))
        original = live.read_bytes()

        result = harness_profile.merge_profile(live, reference)

        self.assertTrue(result["changed"])
        self.assertEqual(result["added_dependencies"],
                         {"@local/dsh-new": "link:../../local-plugins/new-plugin"})
        self.assertEqual(result["added_bundles"], ["@local/dsh-new"])
        self.assertTrue(Path(result["backup"]).is_file())
        self.assertEqual(Path(result["backup"]).read_bytes(), original)
        merged = json.loads(live.read_text(encoding="utf-8"))
        self.assertEqual(
            merged["dependencies"]["@local/dsh-panel"],
            "link:%USERPROFILE%/.dsh/local-plugins/panel",
            "существующая ссылка не перезаписывается")
        self.assertEqual(
            merged["dependencies"]["@local/dsh-personal"],
            "link:%USERPROFILE%/.dsh/local-plugins/personal")
        self.assertEqual(merged["dependencies"]["@local/dsh-new"],
                         "link:../../local-plugins/new-plugin")
        self.assertEqual(merged["dsh"]["profile"]["bundles"], [
            "@deepseek-ai/dsh-base", "@local/dsh-panel", "@local/dsh-personal",
            "@local/dsh-new",
        ])
        self.assertEqual(merged["personal"], {"theme": "dark"})
        leftovers = list(live_profile.glob("*.tmp"))
        self.assertEqual(leftovers, [])

    def test_merge_is_idempotent_without_backup_or_rewrite(self):
        reference, _plugins, _dsh, live_profile = self.paths()
        live = live_profile / "package.json"
        self.write_json(reference, self.profile({
            "@local/dsh-panel": "link:../../local-plugins/panel",
        }, ["@deepseek-ai/dsh-base", "@local/dsh-panel"]))
        self.write_json(live, self.profile({
            "@local/dsh-panel": "link:%USERPROFILE%/.dsh/local-plugins/panel",
        }, ["@deepseek-ai/dsh-base", "@local/dsh-panel"]))
        before = live.read_bytes()
        mtime = live.stat().st_mtime_ns

        first = harness_profile.merge_profile(live, reference)
        second = harness_profile.merge_profile(live, reference)

        self.assertFalse(first["changed"])
        self.assertFalse(second["changed"])
        self.assertIsNone(second["backup"])
        self.assertEqual(live.read_bytes(), before)
        self.assertEqual(live.stat().st_mtime_ns, mtime)
        self.assertEqual(list(live_profile.glob("*.bak-*")), [])

    def test_merge_rejects_broken_json_without_change(self):
        reference, _plugins, _dsh, live_profile = self.paths()
        live = live_profile / "package.json"
        self.write_json(reference, self.profile({
            "@local/dsh-panel": "link:../../local-plugins/panel",
        }, ["@local/dsh-panel"]))
        live.parent.mkdir(parents=True, exist_ok=True)
        live.write_text("{ broken json", encoding="utf-8")
        before = live.read_bytes()

        with self.assertRaises(harness_profile.ProfileError):
            harness_profile.merge_profile(live, reference)

        self.assertEqual(live.read_bytes(), before)
        self.assertEqual(list(live_profile.glob("*.bak-*")), [])

    def test_personal_plugin_outside_reference_is_not_an_error(self):
        reference, plugins, dsh_home, live_profile = self.paths()
        live = live_profile / "package.json"
        self.write_json(reference, self.profile({
            "@local/dsh-panel": "link:../../local-plugins/panel",
        }, ["@deepseek-ai/dsh-base", "@local/dsh-panel"]))
        self.write_json(live, self.profile({
            "@local/dsh-panel": "link:%USERPROFILE%/.dsh/local-plugins/panel",
            "@local/dsh-personal": "link:%USERPROFILE%/.dsh/local-plugins/personal",
        }, ["@deepseek-ai/dsh-base", "@local/dsh-panel", "@local/dsh-personal"]))
        self.write_plugin(plugins, "panel", {"index.js": "same"})
        self.write_plugin(dsh_home / "local-plugins", "panel", {"index.js": "same"})
        # Личный плагин есть в хабе, но его живая копия отличается — это не ошибка эталона.
        self.write_plugin(plugins, "personal", {"index.js": "hub"})
        self.write_plugin(dsh_home / "local-plugins", "personal", {"index.js": "live"})

        merged = harness_profile.merge_profile(live, reference)
        compared = harness_profile.compare_profile(
            live, reference, plugins, dsh_home)

        self.assertFalse(merged["changed"])
        self.assertTrue(compared["ok"])
        self.assertEqual(compared["missing_dependencies"], {})
        self.assertEqual(compared["missing_bundles"], [])
        self.assertEqual(compared["extra_dependencies"], ["@local/dsh-personal"])
        self.assertEqual(compared["extra_bundles"], ["@local/dsh-personal"])
        self.assertEqual(compared["plugin_differences"], [])
        personal = next(p for p in compared["plugins"] if p["name"] == "personal")
        self.assertFalse(personal["in_reference"])
        self.assertEqual(personal["state"], "diff")

    def test_compare_reports_missing_entries_and_file_diff(self):
        reference, plugins, dsh_home, live_profile = self.paths()
        live = live_profile / "package.json"
        self.write_json(reference, self.profile({
            "@local/dsh-panel": "link:../../local-plugins/panel",
            "@local/dsh-new": "link:../../local-plugins/new-plugin",
        }, ["@deepseek-ai/dsh-base", "@local/dsh-panel", "@local/dsh-new"]))
        self.write_json(live, self.profile({
            "@local/dsh-panel": "link:%USERPROFILE%/.dsh/local-plugins/panel",
        }, ["@deepseek-ai/dsh-base", "@local/dsh-panel"]))
        self.write_plugin(plugins, "panel", {
            "index.js": "same",
            "docs/DETAIL.md": "hub",
            "cordis.patch.yml": "root: hub",
            "node_modules/pkg/index.js": "hub-module",
        })
        self.write_plugin(dsh_home / "local-plugins", "panel", {
            "index.js": "same",
            "docs/DETAIL.md": "live",
            "cordis.patch.yml": "root: personal",
            "node_modules/pkg/index.js": "live-module",
        })

        compared = harness_profile.compare_profile(
            live, reference, plugins, dsh_home)

        self.assertFalse(compared["ok"])
        self.assertEqual(compared["missing_dependencies"],
                         {"@local/dsh-new": "link:../../local-plugins/new-plugin"})
        self.assertEqual(compared["missing_bundles"], ["@local/dsh-new"])
        plugin = compared["plugins"][0]
        self.assertEqual(plugin["name"], "panel")
        self.assertEqual(plugin["state"], "diff")
        # cordis.patch.yml и node_modules не считаются расхождением.
        self.assertEqual(plugin["differences"], ["diff docs/DETAIL.md"])

    def test_compare_ignores_cordis_patch_and_node_modules(self):
        reference, plugins, dsh_home, live_profile = self.paths()
        live = live_profile / "package.json"
        self.write_json(reference, self.profile({
            "@local/dsh-panel": "link:../../local-plugins/panel",
        }, ["@local/dsh-panel"]))
        self.write_json(live, self.profile({
            "@local/dsh-panel": "link:%USERPROFILE%/.dsh/local-plugins/panel",
        }, ["@local/dsh-panel"]))
        self.write_plugin(plugins, "panel", {
            "index.js": "same",
            "cordis.patch.yml": "root: hub",
            "node_modules/dep/index.js": "hub-module",
        })
        self.write_plugin(dsh_home / "local-plugins", "panel", {
            "index.js": "same",
            "cordis.patch.yml": "root: personal",
            "node_modules/dep/index.js": "live-module",
        })

        compared = harness_profile.compare_profile(
            live, reference, plugins, dsh_home)

        self.assertTrue(compared["ok"])
        self.assertEqual(compared["plugins"][0]["state"], "match")
        self.assertEqual(compared["plugins"][0]["differences"], [])

    def test_verify_checks_bundles_and_node_modules_at_local(self):
        reference, _plugins, _dsh, live_profile = self.paths()
        live = live_profile / "package.json"
        self.write_json(reference, self.profile({
            "@local/dsh-panel": "link:../../local-plugins/panel",
        }, ["@deepseek-ai/dsh-base", "@local/dsh-panel"]))
        self.write_json(live, self.profile({
            "@local/dsh-panel": "link:%USERPROFILE%/.dsh/local-plugins/panel",
        }, ["@deepseek-ai/dsh-base"]))
        # Каталог с именем плагина вместо имени пакета не засчитывается.
        (live_profile / "node_modules" / "@local" / "panel").mkdir(parents=True)

        result = harness_profile.verify_profile(live, reference)

        self.assertFalse(result["ok"])
        self.assertEqual(result["missing_bundles"], ["@local/dsh-panel"])
        self.assertEqual(result["missing_node_modules"], ["@local/dsh-panel"])

        (live_profile / "node_modules" / "@local" / "dsh-panel").mkdir(parents=True)
        data = json.loads(live.read_text(encoding="utf-8"))
        data["dsh"]["profile"]["bundles"].append("@local/dsh-panel")
        self.write_json(live, data)
        self.assertTrue(harness_profile.verify_profile(live, reference)["ok"])

    def test_export_copies_live_profile_and_records_differences(self):
        reference, plugins, dsh_home, live_profile = self.paths()
        live = live_profile / "package.json"
        self.write_json(reference, self.profile({
            "@local/dsh-context-coach": "link:../../local-plugins/context-coach",
            "@local/dsh-new": "link:../../local-plugins/new-plugin",
        }, ["@deepseek-ai/dsh-base", "@local/dsh-context-coach", "@local/dsh-new"]))
        self.write_json(live, self.profile({
            "@local/dsh-context-coach": "link:%USERPROFILE%/.dsh/local-plugins/context-coach",
        }, ["@deepseek-ai/dsh-base", "@local/dsh-context-coach"]))
        (live_profile / "cordis.yml").write_text("[]\n", encoding="utf-8")
        self.write_plugin(plugins, "context-coach", {"docs/DETAIL.md": "hub"})
        self.write_plugin(dsh_home / "local-plugins", "context-coach",
                          {"docs/DETAIL.md": "live"})
        target = self.root / "config" / "harness" / "desktop"
        live_bytes = live.read_bytes()

        meta = harness_profile.export_profile(
            "desktop", dsh_home, target, reference, plugins)

        self.assertEqual((target / "package.json").read_bytes(), live_bytes)
        self.assertTrue((target / "cordis.yml").is_file())
        saved = json.loads((target / "_export.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["missingDependencies"],
                         {"@local/dsh-new": "link:../../local-plugins/new-plugin"})
        self.assertEqual(saved["missingBundles"], ["@local/dsh-new"])
        self.assertEqual(len(saved["files"]), 2)
        panel = next(p for p in saved["plugins"] if p["name"] == "context-coach")
        self.assertEqual(panel["state"], "diff")
        self.assertEqual(panel["differences"], ["diff docs/DETAIL.md"])
        self.assertEqual(meta["profile"], "desktop")


if __name__ == "__main__":
    unittest.main(verbosity=2)
