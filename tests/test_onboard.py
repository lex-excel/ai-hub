"""Мастер первой настройки: знакомство, проекты и личный слой (T-0174, P-0033).

Проверяется главное обещание: после установки хаб знакомится с пользователем,
подключает его проекты и сохраняет личные значения только в личный слой.
Повторный запуск ничего не меняет, секреты не покидают .env.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов

import onboard  # noqa: E402


def make_hub(root: Path) -> Path:
    """Минимальный хаб: шаблон проекта и каталоги личного слоя."""
    hub = root / "hub"
    for name in ("storage", "config", "knowledge/facts", "projects"):
        (hub / name).mkdir(parents=True, exist_ok=True)
    template = hub / "projects" / "_TEMPLATE"
    template.mkdir(parents=True, exist_ok=True)
    for item in (HUB / "projects" / "_TEMPLATE").glob("*.md"):
        (template / item.name).write_text(item.read_text(encoding="utf-8"), encoding="utf-8")
    return hub


def make_projects(root: Path) -> Path:
    """Дерево с проектами: Git, Node.js, Python, мусор и пустая папка."""
    projects = root / "projects"
    alpha = projects / "alpha"
    alpha.mkdir(parents=True)
    (alpha / ".git").mkdir()
    (alpha / "README.md").write_text(
        "# Alpha\n\nПроект для расчётов и отчётов по складу.\n", encoding="utf-8")
    beta = projects / "beta"
    beta.mkdir()
    (beta / "package.json").write_text("{}", encoding="utf-8")
    gamma = projects / "group" / "gamma"
    gamma.mkdir(parents=True)
    (gamma / "pyproject.toml").write_text("", encoding="utf-8")
    ignored = projects / "node_modules" / "pkg"
    ignored.mkdir(parents=True)
    (ignored / "package.json").write_text("{}", encoding="utf-8")
    empty = projects / "empty"
    empty.mkdir()
    (empty / "notes.txt").write_text("x", encoding="utf-8")
    return projects


def tree_hashes(root: Path) -> dict:
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            result[path.relative_to(root).as_posix()] = path.read_bytes()
    return result


class AnswersTests(unittest.TestCase):
    def test_defaults(self):
        data = onboard.normalize_answers({})
        self.assertEqual(data["person"]["language"], "ru")
        self.assertEqual(data["person"]["detail"], "full")
        self.assertEqual(data["brand"], {"name": "AI-Hub", "mark": "aihub"})
        self.assertEqual(data["level"], "L1")

    def test_flat_and_nested(self):
        flat = onboard.normalize_answers({"name": "Анна", "brand_name": "Офис", "roots": "D:/one;D:/two"})
        self.assertEqual(flat["person"]["name"], "Анна")
        self.assertEqual(flat["brand"]["name"], "Офис")
        self.assertEqual(len(flat["roots"]), 2)
        nested = onboard.normalize_answers({"person": {"name": "Пётр", "language": "en", "detail": "short"}})
        self.assertEqual(nested["person"]["language"], "en")
        self.assertEqual(nested["person"]["detail"], "short")

    def test_invalid(self):
        for bad in ({"person": {"language": "de"}}, {"person": {"detail": "middle"}},
                    {"level": "L9"}, {"roots": 42}, "строка"):
            with self.assertRaises(onboard.AnswersError):
                onboard.normalize_answers(bad)

    def test_slug(self):
        self.assertEqual(onboard.slugify("Мой Проект"), "moy-proekt")
        self.assertEqual(onboard.slugify("***"), "project")
        self.assertEqual(onboard.slugify("***", fallback=""), "")
        self.assertEqual(onboard.slugify("A" * 100)[-1:], "a")


class DiscoverTests(unittest.TestCase):
    def test_finds_projects_and_skips_noise(self):
        with tempfile.TemporaryDirectory() as tmp:
            projects = make_projects(Path(tmp))
            found = onboard.discover_projects([str(projects)])
        slugs = [item["slug"] for item in found]
        self.assertEqual(slugs, ["alpha", "beta", "gamma"])
        self.assertEqual(found[0]["purpose"], "Проект для расчётов и отчётов по складу.")
        self.assertTrue(found[1]["purpose"] == "")
        self.assertIn("Node.js", found[1]["stack"])
        self.assertIn("Python", found[2]["stack"])

    def test_slug_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("one", "two"):
                folder = root / name / "video"
                folder.mkdir(parents=True)
                (folder / "package.json").write_text("{}", encoding="utf-8")
            found = onboard.discover_projects([str(root / "one"), str(root / "two")])
        self.assertEqual([item["slug"] for item in found], ["video", "video-2"])

    def test_broken_root_is_ignored(self):
        self.assertEqual(onboard.discover_projects(["/нет/такой/папки"]), [])

    def test_remote_without_credentials(self):
        self.assertEqual(onboard.sanitize_remote("https://user:tok@github.com/a/b.git"),
                         "https://github.com/a/b.git")
        self.assertEqual(onboard.sanitize_remote("git@github.com:a/b.git"), "git@github.com:a/b.git")
        self.assertEqual(onboard.sanitize_remote(""), "")


class ApplyTests(unittest.TestCase):
    def answers(self, projects: Path, root: Path, **extra):
        data = {
            "person": {"name": "Анна", "language": "ru", "detail": "short", "role": "Склад"},
            "brand": {"name": "Офис Анны"},
            "roots": [str(projects)],
            "backup_root": str(root / "backups"),
        }
        data.update(extra)
        return onboard.normalize_answers(data)

    def test_writes_personal_layer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hub = make_hub(root)
            projects = make_projects(root)
            report = onboard.apply(hub=hub, answers=self.answers(projects, root))
            state = json.loads((hub / "storage/onboarding.json").read_text(encoding="utf-8"))
            self.assertTrue(state["completed"])
            self.assertEqual(state["person"]["name"], "Анна")
            self.assertEqual([item["slug"] for item in state["projects"]], ["alpha", "beta", "gamma"])
            self.assertEqual(json.loads((hub / "config/branding.json").read_text(encoding="utf-8"))["name"],
                             "Офис Анны")
            profile = (hub / "knowledge/facts/owner-profile.md").read_text(encoding="utf-8")
            self.assertIn("Анна", profile)
            self.assertIn("Склад", profile)
            passport = (hub / "projects/alpha/PROJECT.md").read_text(encoding="utf-8")
            self.assertIn("Рабочая папка: `", passport)
            self.assertIn(str(projects / "alpha"), passport)
            self.assertIn("Проект для расчётов", passport)
            self.assertTrue((hub / "projects/alpha/STATE.md").exists())
            self.assertIn("projects/alpha/PROJECT.md", report["changed"])

    def test_second_run_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hub = make_hub(root)
            answers = self.answers(make_projects(root), root)
            onboard.apply(hub=hub, answers=answers)
            before = tree_hashes(hub)
            report = onboard.apply(hub=hub, answers=answers)
            self.assertEqual(report["changed"], [])
            self.assertEqual(before, tree_hashes(hub))

    def test_two_profiles_differ(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = make_hub(root / "one")
            second = make_hub(root / "two")
            projects = make_projects(root)
            onboard.apply(hub=first, answers=onboard.normalize_answers({
                "person": {"name": "Пётр", "language": "en", "detail": "full"},
                "brand": {"name": "Studio"}, "roots": [str(projects)]}))
            onboard.apply(hub=second, answers=onboard.normalize_answers({
                "person": {"name": "Анна", "language": "ru", "detail": "short"},
                "brand": {"name": "Офис"}, "roots": [str(projects / "alpha")]}))
            one = json.loads((first / "storage/onboarding.json").read_text(encoding="utf-8"))
            two = json.loads((second / "storage/onboarding.json").read_text(encoding="utf-8"))
            self.assertEqual(one["person"]["language"], "en")
            self.assertEqual(two["person"]["language"], "ru")
            self.assertNotEqual(one["brand"], two["brand"])
            self.assertEqual([item["slug"] for item in two["projects"]], ["alpha"])

    def test_existing_passport_and_brand_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hub = make_hub(root)
            (hub / "config/branding.json").write_text(
                json.dumps({"schema": 1, "name": "Своё имя", "mark": "svoe"}), encoding="utf-8")
            projects = make_projects(root)
            onboard.apply(hub=hub, answers=onboard.normalize_answers({"roots": [str(projects)]}))
            passport = hub / "projects/alpha/PROJECT.md"
            passport.write_text("# моя правка\n", encoding="utf-8")
            report = onboard.apply(hub=hub, answers=onboard.normalize_answers({"roots": [str(projects)]}))
            self.assertEqual(passport.read_text(encoding="utf-8"), "# моя правка\n")
            self.assertIn("projects/alpha/PROJECT.md", report["skipped"])
            self.assertIn("config/branding.json", report["skipped"])
            self.assertEqual(json.loads((hub / "config/branding.json").read_text(encoding="utf-8"))["name"],
                             "Своё имя")

    def test_secrets_do_not_leave_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hub = make_hub(root)
            (hub / ".env").write_text("DEEPSEEK_API_KEY=super-secret-value-42\n", encoding="utf-8")
            projects = make_projects(root)
            answers_file = root / "answers.json"
            answers_file.write_text(json.dumps({"person": {"name": "Анна"},
                                                "roots": [str(projects)]}), encoding="utf-8")
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = onboard.run(["--answers", str(answers_file)], hub=hub)
            self.assertEqual(code, 0)
            self.assertNotIn("super-secret-value-42", buffer.getvalue())
            for name, content in tree_hashes(hub).items():
                if name == ".env":
                    continue  # секрет живёт только здесь, его вписал пользователь
                self.assertNotIn(b"super-secret-value-42", content, name)

    def test_check_reflects_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hub = make_hub(root)
            self.assertEqual(onboard.run(["--check"], hub=hub), 1)
            onboard.apply(hub=hub, answers=onboard.normalize_answers({"roots": []}))
            self.assertEqual(onboard.run(["--check"], hub=hub), 0)
            (hub / "knowledge/facts/owner-profile.md").unlink()
            self.assertEqual(onboard.run(["--check"], hub=hub), 1)

    def test_core_next_steps_are_optional_provider_setup(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub = make_hub(Path(tmp))
            report = onboard.apply(hub=hub, answers=onboard.normalize_answers({"roots": []}))
            text = onboard.render(report)
            self.assertIn("Core работает без API-ключей", text)
            self.assertIn("doctor --core", text)
            self.assertIn("server.py --root . --port 8765", text)
            self.assertIn("Harness-профиль только по явному выбору", text)
            self.assertNotIn("ExecutionPolicy Bypass", text)
            self.assertNotIn("нужен хотя бы один провайдер", text)


if __name__ == "__main__":
    unittest.main()
