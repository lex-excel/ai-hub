"""Регрессии этапов P-0029."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import hubtest
import steps


class Steps(unittest.TestCase):
    body = "## Цель\nСделать отчёт\n## Критерии готовности\n- Таблица\n- Вывод\n"

    def test_proof(self):
        parts = steps.graph(self.body, "code-change")
        self.assertEqual([i["id"] for i in parts], ["main", "review"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = root / "report"
            f.write_text("a", encoding="utf-8")
            item = {"path": "report", "sha256": steps.digest(root, "report")}
            proofs = {"main": {"1": item, "2": item}}
            self.assertEqual(steps.state(parts, proofs, root)["review"], "готово к запуску")
            proofs["review"] = {**proofs["main"], "_parents": steps.versions(parts[1], proofs)}
            self.assertEqual(steps.state(parts, proofs, root)["review"], "принято")
            proofs["main"]["_version"] = "new"
            self.assertEqual(steps.state(parts, proofs, root)["review"], "перепроверить")
            f.write_text("b", encoding="utf-8")
            self.assertEqual(steps.state(parts, proofs, root), {"main": "перепроверить", "review": "ожидает"})
            self.assertEqual(steps.state(parts, {}, root, ["main"])["main"], "остановлено")

    def test_completion(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d, patch.object(steps.delegate, "project_dir", return_value=Path(d)):
            root = Path(d)
            meta = {"type": "plan"}
            scope = steps.hub.scope_digest(meta, self.body)
            file = root / "output"
            file.write_text("отчёт", encoding="utf-8")
            evidence = dict(path="output", sha256=steps.digest(root, "output"))
            saved = root / f"step-{scope}-main.json"
            self.assertTrue(steps.hub.stages_required(f"[steps:{scope}:main:verify]", scope, root))
            with self.assertRaises(ValueError):
                steps.check_completion(meta, self.body, root)
            saved.write_text(json.dumps({"proof": {"1": evidence, "2": evidence}}), encoding="utf-8")
            steps.check_completion(meta, self.body, root)
            file.write_text("переделано", encoding="utf-8")
            with self.assertRaises(ValueError):
                steps.check_completion(meta, self.body, root)

    def test_graph(self):
        a = dict(id="a", goal="a", files=["dir"], after=[], checks=[1], type="code-change")
        b = dict(a, id="b", files=["DIR/file"], checks=[2])

        def plan():
            return steps.graph(self.body + "## Подзадачи\n" + json.dumps([a, b]), "code-change")

        with self.assertRaises(ValueError):
            plan()
        b["files"] = ["other"]
        self.assertEqual(len(plan()), 2)
        b["after"] = ["a"]
        a["after"] = ["b"]
        with self.assertRaises(ValueError):
            plan()

    def test_run_once_then_retry(self):
        from argparse import Namespace
        from unittest.mock import patch
        args = Namespace(task="T-9000", run="main", retry=None, reason="", verify=None)
        meta = dict(id=args.task, status="RUNNING", type="plan", level="L1")
        scope = steps.hub.scope_digest(meta, self.body)
        parts = steps.graph(self.body, "plan")
        with (tempfile.TemporaryDirectory() as d,
              patch.object(steps, "checkpoint"),
              patch.object(steps.dispatch, "build_brief", return_value=dict(ready=True, selected_route="standard")),
              patch.object(steps.delegate, "build_plan", return_value={"scope": scope}),
              patch.object(steps.delegate, "execute", return_value={"ok": False}) as execute):
            root = Path(d)
            def attempt():
                return steps.operate(args, meta, self.body, scope, root, parts, root,
                                     *steps.load_steps(parts, scope, root))
            self.assertEqual(attempt(), 3)
            with self.assertRaises(ValueError):
                attempt()
            args.retry, args.reason = "main", "исполнитель остановлен"
            self.assertEqual(attempt(), 3)
            with self.assertRaises(FileExistsError):
                attempt()
            self.assertEqual(execute.call_count, 2)

    def test_paths(self):
        for name in ["../file", "C:/file", "storage/file", "STORAGE/file", "x/.ENV", ".env", "/file", "a/../file"]:
            with self.assertRaises(ValueError):
                steps.safe_path(name)
