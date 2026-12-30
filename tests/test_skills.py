"""Проверки реестра навыков (tools/skills.py)."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов (I-0035)

import skills  # noqa: E402


def write_skill(root: Path, name: str, description: str, when: list[str],
                body: str = "# Навык\n\n" + "Проверяемый шаг. " * 20) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    path = folder / "SKILL.md"
    path.write_text(
        "---\n"
        f"name: {name}\n"
        f'description: "{description}"\n'
        f"when: [{', '.join(when)}]\n"
        "tags: [test]\n"
        "level: L2\n"
        "cost: free\n"
        "---\n\n" + body,
        encoding="utf-8",
    )
    return path


class FakeNet:
    """Подмена Network: словари «фрагмент URL → ответ»."""

    def __init__(self, text=None, payload=None):
        self.text_responses = text or {}
        self.json_responses = payload or {}
        self.calls: list[str] = []

    def text(self, url, timeout=None):
        self.calls.append(url)
        for fragment, value in self.text_responses.items():
            if fragment in url:
                if isinstance(value, Exception):
                    raise value
                return value
        raise skills.SkillCatalogError(f"HTTP 404: {url}", status=404)

    def json(self, url, timeout=None):
        self.calls.append(url)
        for fragment, value in self.json_responses.items():
            if fragment in url:
                if isinstance(value, Exception):
                    raise value
                return value
        raise skills.SkillCatalogError(f"HTTP 404: {url}", status=404)


SKILL_MD = """---
name: xlsx
description: "Create and edit spreadsheets."
---

# XLSX

Скачай пример: curl https://example.com/data.csv
"""


class FrontmatterTests(unittest.TestCase):
    def test_inline_lists(self):
        meta, body = skills.parse_frontmatter(
            "---\nname: x\ndescription: \"a: b\"\nwhen: [one, two]\n---\n\n# T\n"
        )
        self.assertEqual(meta["name"], "x")
        self.assertEqual(meta["description"], "a: b")
        self.assertEqual(meta["when"], ["one", "two"])
        self.assertIn("# T", body)

    def test_multiline_list(self):
        meta, _ = skills.parse_frontmatter(
            "---\nname: x\ndescription: d\nwhen:\n  - one\n  - two\n---\n"
        )
        self.assertEqual(meta["when"], ["one", "two"])

    def test_unclosed_frontmatter_raises(self):
        with self.assertRaises(skills.SkillError):
            skills.parse_frontmatter("---\nname: x\n")


class FindTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        write_skill(self.root, "task-decomposition", "Разбить задачу на подзадачи.",
                    ["декомпозиция", "раздать подзадачи", "subtasks"])
        write_skill(self.root, "budget-guard", "Проверить бюджет и остатки.",
                    ["бюджет", "деньги", "cost"])
        self.skills = skills.load_skills(self.root)

    def test_finds_relevant_skill_first(self):
        found = skills.find_skills("раздать подзадачи моделям", self.skills)
        self.assertTrue(found)
        self.assertEqual(found[0]["name"], "task-decomposition")
        self.assertGreater(found[0]["score"], 0)

    def test_empty_query_returns_all(self):
        self.assertEqual(len(skills.find_skills("", self.skills, limit=10)), 2)

    def test_limit(self):
        self.assertEqual(len(skills.find_skills("задача", self.skills, limit=1)), 1)

    def test_no_match(self):
        self.assertEqual(skills.find_skills("совершенно другой запрос", self.skills), [])

    def test_body_only_does_not_match(self):
        # «Проверяемый шаг» есть в теле обоих навыков: общее слово весит 0.
        self.assertEqual(skills.find_skills("проверяемый шаг", self.skills), [])

    def test_trigger_beats_body(self):
        write_skill(self.root, "reviewer", "Проверить результат.",
                    ["проверка кода", "ревью"])
        items = skills.load_skills(self.root)
        found = skills.find_skills("проверка кода", items)
        self.assertEqual(found[0]["name"], "reviewer")

    def test_relative_threshold_hides_weak_match(self):
        write_skill(self.root, "weak", "Слабое совпадение.", ["особый термин"])
        items = skills.load_skills(self.root)
        found = skills.find_skills("особый термин подзадачи", items)
        self.assertEqual([item["name"] for item in found][0], "weak")
        self.assertNotIn("budget-guard", [item["name"] for item in found])

    def test_find_json_uses_public_relative_metadata(self):
        from contextlib import redirect_stdout
        output = io.StringIO()
        with mock.patch.object(skills, "_load_for_cli", return_value=self.skills), redirect_stdout(output):
            self.assertEqual(skills.main(["find", "раздать подзадачи", "--json"]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result[0]["name"], "task-decomposition")
        self.assertFalse(Path(result[0]["rel"]).is_absolute())
        self.assertNotIn("path", result[0])
        self.assertNotIn("body", result[0])
        self.assertGreater(result[0]["score"], 0)


class ValidateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_valid(self):
        write_skill(self.root, "one", "desc", ["a"])
        result = skills.validate_skills(skills.load_skills(self.root))
        self.assertTrue(result["ok"], result)

    def test_duplicate_name(self):
        write_skill(self.root, "one", "desc", ["a"])
        write_skill(self.root, "one-copy", "desc", ["b"])
        items = skills.load_skills(self.root)
        items[1]["name"] = "one"
        result = skills.validate_skills(items)
        self.assertFalse(result["ok"])
        self.assertTrue(any("уже занято" in error for error in result["errors"]))

    def test_missing_description(self):
        path = write_skill(self.root, "one", "desc", ["a"])
        text = path.read_text(encoding="utf-8").replace('description: "desc"\n', "")
        path.write_text(text, encoding="utf-8")
        result = skills.validate_skills(skills.load_skills(self.root))
        self.assertFalse(result["ok"])

    def test_bad_level(self):
        path = write_skill(self.root, "one", "desc", ["a"])
        path.write_text(path.read_text(encoding="utf-8").replace("level: L2", "level: L9"),
                        encoding="utf-8")
        result = skills.validate_skills(skills.load_skills(self.root))
        self.assertFalse(result["ok"])

    def test_repo_skills_are_valid(self):
        result = skills.validate_skills(skills.load_skills())
        self.assertTrue(result["ok"], result)

    def test_quarantine_is_not_loaded(self):
        write_skill(self.root, "visible", "Видимый навык.", ["видно"])
        write_skill(self.root / "_incoming", "hidden", "Карантин.", ["скрыто"])
        names = [item["name"] for item in skills.load_skills(self.root)]
        self.assertEqual(names, ["visible"])


class CatalogTests(unittest.TestCase):
    def test_parses_items_and_query(self):
        net = FakeNet(payload={"api/search": {"skills": [
            {"id": "anthropics/skills/xlsx", "name": "xlsx", "installs": 212900,
             "source": "anthropics/skills"},
            {"id": "someone/repo/odd", "name": "", "installs": "много"},
        ]}})
        items = skills.search_catalog("xlsx formulas", limit=2, net=net)
        self.assertIn("q=xlsx+formulas", net.calls[0])
        self.assertIn("limit=2", net.calls[0])
        self.assertEqual(items[0]["url"], "https://skills.sh/anthropics/skills/xlsx")
        self.assertEqual(items[0]["installs"], 212900)
        self.assertEqual(items[1]["installs"], 0)

    def test_skips_items_without_id(self):
        net = FakeNet(payload={"api/search": {"skills": [{"id": ""}, {"name": "no-id"}]}})
        self.assertEqual(skills.search_catalog("x", net=net), [])

    def test_network_failure_is_catalog_error(self):
        net = FakeNet(payload={"api/search": skills.SkillCatalogError("нет сети")})
        with self.assertRaises(skills.SkillCatalogError):
            skills.search_catalog("office docx", net=net)

    def test_unexpected_payload(self):
        net = FakeNet(payload={"api/search": {"skills": "не список"}})
        with self.assertRaises(skills.SkillCatalogError):
            skills.search_catalog("x", net=net)

    def test_empty_query_rejected(self):
        with self.assertRaises(skills.SkillCatalogError):
            skills.search_catalog("   ")

    def test_limit_is_clamped(self):
        net = FakeNet(payload={"api/search": {"skills": []}})
        skills.search_catalog("x", limit=999, net=net)
        self.assertIn(f"limit={skills.CATALOG_MAX}", net.calls[0])

    def test_cli_discover_json(self):
        with mock.patch.object(skills, "search_catalog", return_value=[
            {"id": "a/b/c", "name": "c", "installs": 5,
             "source": "a/b", "url": "https://skills.sh/a/b/c"},
        ]):
            with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                code = skills.main(["discover", "x", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["items"][0]["id"], "a/b/c")


class AdoptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_downloads_to_quarantine_with_provenance(self):
        net = FakeNet(
            text={"raw.githubusercontent.com/anthropics/skills/HEAD/skills/xlsx":
                  SKILL_MD},
            payload={"audit/anthropics/skills/xlsx": {"audits": [
                {"provider": "Snyk", "status": "pass", "riskLevel": "LOW",
                 "summary": "No issues"}]}},
        )
        result = skills.adopt_skill("anthropics/skills/xlsx", root=self.root, net=net)
        folder = self.root / "_incoming" / "xlsx"
        self.assertEqual(result["slug"], "xlsx")
        self.assertTrue((folder / "SKILL.md").is_file())
        note = (folder / "SOURCE.md").read_text(encoding="utf-8")
        self.assertIn("anthropics/skills/xlsx", note)
        self.assertIn(hashlib.sha256(SKILL_MD.encode("utf-8")).hexdigest(), note)
        self.assertIn("Snyk pass", note)
        self.assertTrue(result["risks"])

    def test_failed_audit_blocks_adoption(self):
        net = FakeNet(
            text={"raw.githubusercontent.com/anthropics/skills/HEAD/skills/xlsx":
                  SKILL_MD},
            payload={"audit": {"audits": [
                {"provider": "Socket", "status": "fail", "summary": "malware"}]}},
        )
        with self.assertRaises(skills.SkillError):
            skills.adopt_skill("anthropics/skills/xlsx", root=self.root, net=net)
        self.assertFalse((self.root / "_incoming" / "xlsx").exists())

    def test_rejects_existing_skill(self):
        write_skill(self.root, "xlsx", "Уже есть.", ["таблицы"])
        net = FakeNet()
        with self.assertRaises(skills.SkillError):
            skills.adopt_skill("anthropics/skills/xlsx", root=self.root, net=net)

    def test_bad_id(self):
        with self.assertRaises(skills.SkillCatalogError):
            skills.parse_skill_id("xlsx")
        with self.assertRaises(skills.SkillCatalogError):
            skills.parse_skill_id("../etc/passwd")


class PromoteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_requires_frontmatter_fields(self):
        write_skill(self.root / "_incoming", "draft", "Черновик.", ["draft"],
                    body="# Черновик\n\n" + "Шаг. " * 30)
        path = self.root / "_incoming" / "draft" / "SKILL.md"
        path.write_text(path.read_text(encoding="utf-8").replace("when: [draft]\n", ""),
                        encoding="utf-8")
        with self.assertRaises(skills.SkillError) as caught:
            skills.promote_skill("draft", root=self.root)
        self.assertIn("when", str(caught.exception))
        self.assertTrue(path.is_file())

    def test_moves_ready_skill(self):
        write_skill(self.root / "_incoming", "ready", "Готовый навык.", ["готово"],
                    body="# Готово\n\n" + "Шаг. " * 30)
        result = skills.promote_skill("ready", root=self.root)
        self.assertTrue((self.root / "ready" / "SKILL.md").is_file())
        self.assertFalse((self.root / "_incoming" / "ready").exists())
        self.assertEqual(result["slug"], "ready")
        self.assertTrue(skills.validate_skills(skills.load_skills(self.root))["ok"])

    def test_unknown_quarantine_item(self):
        with self.assertRaises(skills.SkillError):
            skills.promote_skill("nope", root=self.root)


if __name__ == "__main__":
    unittest.main(verbosity=2)
