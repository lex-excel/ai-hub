"""Доступность провайдеров и маршрутов (T-0147, P-0028).

Проверяется главное обещание: хаб честно говорит, чем может работать сейчас,
не читая секретов и не обходя утверждённых провайдеров.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest  # noqa: E402,F401  — изоляция временных каталогов

import available  # noqa: E402


def cli_all(*names):
    return lambda name: name in names


class EnvTests(unittest.TestCase):
    def test_names_only_without_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "# комментарий\n"
                "DEEPSEEK_API_KEY=secret-value\n"
                "EMPTY=\n"
                "QUOTED=\"quoted\"\n"
                "export EXPORTED=1\n"
                "SPACED = 2\n",
                encoding="utf-8",
            )
            names = available.read_env_names(path)
        self.assertEqual(names, {"DEEPSEEK_API_KEY", "QUOTED", "EXPORTED", "SPACED"})
        self.assertNotIn("secret-value", names)


class ProviderTests(unittest.TestCase):
    def entry(self, name, spec, *, env=(), cli=None, codex=None, today=date(2026, 12, 11)):
        return available.provider_entry(
            name, spec, env=set(env), cli=cli or cli_all("codex", "opencode"),
            codex=codex, today=today)

    def test_api_provider_without_key_is_blocked(self):
        item = self.entry("deepseek-account", {"kind": "api", "status": "active",
                                               "billing": "api", "level_cap": "L1"})
        self.assertFalse(item["available"])
        self.assertIn("DEEPSEEK_API_KEY", item["reason"])

    def test_api_provider_with_key_is_available(self):
        item = self.entry("deepseek-account", {"kind": "api", "status": "active"},
                          env={"DEEPSEEK_API_KEY"})
        self.assertTrue(item["available"])
        self.assertEqual(item["key"], "DEEPSEEK_API_KEY")

    def test_non_active_status_blocks(self):
        item = self.entry("zai", {"kind": "api", "status": "pending-plan"})
        self.assertFalse(item["available"])
        self.assertIn("pending-plan", item["reason"])

    def test_codex_expired_subscription_blocks(self):
        codex = {"subscription": {"paid_until": "2026-12-16", "days_left": -1,
                                  "expired": True}, "blocked": False}
        item = self.entry("openai-codex", {"kind": "cli", "status": "active"}, codex=codex)
        self.assertFalse(item["available"])
        self.assertIn("истекла", item["reason"])

    def test_codex_blocked_window_blocks(self):
        codex = {"subscription": {"paid_until": "2026-12-31", "days_left": 20,
                                  "expired": False}, "blocked": True, "used_percent": 98.0}
        item = self.entry("openai-codex", {"kind": "cli", "status": "active"}, codex=codex)
        self.assertFalse(item["available"])
        self.assertIn("98", item["reason"])

    def test_codex_without_cli_is_blocked(self):
        codex = {"subscription": {"paid_until": "2026-12-31", "days_left": 20,
                                  "expired": False}, "blocked": False}
        item = self.entry("openai-codex", {"kind": "cli", "status": "active"},
                          codex=codex, cli=cli_all())
        self.assertFalse(item["available"])
        self.assertIn("CLI", item["reason"])

class RouteTests(unittest.TestCase):
    providers = {
        "openai-codex": {"name": "openai-codex", "available": True, "reason": "ok", "action": "ok"},
        "deepseek-account": {"name": "deepseek-account", "available": False,
                             "reason": "нет ключа DEEPSEEK_API_KEY в .env",
                             "action": "вписать ключ"},
    }
    approved = ["openai-codex"]

    def route(self, name, spec, *, level="L1", approved=None):
        return available.route_entry(name, spec, self.providers, level=level,
                                     approved=self.approved if approved is None else approved)

    def test_route_with_unavailable_provider(self):
        item = self.route("fast", {"provider": "deepseek-account", "billing": "api",
                                   "max_level": "L1"})
        self.assertFalse(item["available"])
        self.assertIn("DEEPSEEK_API_KEY", item["reason"])

    def test_route_above_level_cap(self):
        item = self.route("free", {"provider": "openai-codex", "billing": "free",
                                   "max_level": "L0"})
        self.assertFalse(item["available"])
        self.assertIn("L0", item["reason"])

    def test_unapproved_provider_is_blocked_for_l1(self):
        providers = dict(self.providers)
        providers["polza"] = {"name": "polza", "available": True, "reason": "ok", "action": "ok"}
        item = available.route_entry("fast", {"provider": "polza", "billing": "api",
                                              "max_level": "L1"}, providers, level="L1",
                                     approved=["openai-codex"])
        self.assertFalse(item["available"])
        self.assertIn("approved_providers", item["reason"])

    def test_unapproved_provider_is_ok_for_l0(self):
        providers = {"polza": {"name": "polza", "available": True, "reason": "ok", "action": "ok"}}
        item = available.route_entry("free", {"provider": "polza", "billing": "api",
                                              "max_level": "L1"}, providers, level="L0",
                                     approved=["openai-codex"])
        self.assertTrue(item["available"])


class SnapshotTests(unittest.TestCase):
    def write_files(self, root: Path, *, paid_until: str, key: str | None) -> dict:
        providers = root / "providers.yaml"
        providers.write_text(
            "providers:\n"
            "  openai-codex:\n"
            "    kind: cli\n"
            "    billing: plan\n"
            "    level_cap: L1\n"
            "    status: active\n"
            "  deepseek-account:\n"
            "    kind: api\n"
            "    billing: api\n"
            "    level_cap: L1\n"
            "    status: active\n",
            encoding="utf-8")
        routes = root / "routes.yaml"
        routes.write_text(
            f"codex_paid_until: \"{paid_until}\"\n"
            "approved_providers: [openai-codex, deepseek-account]\n"
            "routes:\n"
            "  standard:\n"
            "    worker: codex\n"
            "    provider: openai-codex\n"
            "    model: gpt-x\n"
            "    billing: plan\n"
            "    max_level: L1\n"
            "    match: [gpt-x]\n"
            "  fast:\n"
            "    worker: opencode\n"
            "    provider: deepseek-account\n"
            "    model: deepseek-x\n"
            "    billing: api\n"
            "    max_level: L1\n"
            "    match: [deepseek-x]\n"
            "types:\n"
            "  code-change:\n"
            "    executor: codex\n"
            "    provider: openai-codex\n"
            "    billing: plan\n"
            "    acceptance: tests\n",
            encoding="utf-8")
        env = root / ".env"
        env.write_text(f"DEEPSEEK_API_KEY={key}\n" if key else "", encoding="utf-8")
        return {"providers_path": providers, "routes_path": routes, "env_path": env,
                "balances_path": root / "none.json", "subscriptions_path": root / "subscriptions.yaml"}

    def test_expired_codex_makes_standard_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = self.write_files(Path(tmp), paid_until="2026-12-10", key="k")
            result = available.snapshot(level="L1", today=date(2026, 12, 11),
                                        cli=cli_all("codex", "opencode"), **paths)
        by_route = {item["route"]: item for item in result["routes"]}
        self.assertFalse(by_route["standard"]["available"])
        self.assertIn("истекла", by_route["standard"]["reason"])
        self.assertTrue(by_route["fast"]["available"])
        self.assertEqual(result["summary"]["routes_available"], 1)

    def test_snapshot_does_not_leak_key_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = self.write_files(Path(tmp), paid_until="2026-12-30", key="super-secret")
            result = available.snapshot(level="L1", today=date(2026, 12, 11),
                                        cli=cli_all("codex"), **paths)
        self.assertNotIn("super-secret", json.dumps(result, ensure_ascii=False))


class TransportTests(unittest.TestCase):
    routes = {
        "standard": {"worker":"codex","provider":"openai-codex","billing":"plan","max_level":"L1"},
        "fast": {"worker":"opencode","provider":"deepseek-account","billing":"api","max_level":"L1"},
        "deep": {"worker":"opencode","provider":"deepseek-account","billing":"api","max_level":"L1"},
        "free": {"worker":"opencode","provider":"opencode","billing":"free","max_level":"L0"},
    }
    approved = ["openai-codex","deepseek-account"]
    providers = {name:{"name":name,"available":True,"reason":"synthetic ready","action":"ok"}
                 for name in ("openai-codex","deepseek-account","opencode")}

    def route_map(self, cli, level="L0"):
        return {r["route"]:r for r in available.routes_report(self.routes,self.providers,level=level,approved=self.approved,cli=cli)}

    def test_cli_absent_blocks_paid_and_free_not_key(self):
        rows=self.route_map(cli_all("codex"))
        self.assertTrue(rows["standard"]["available"])
        for name in ("fast","deep","free"):
            row=rows[name]
            self.assertTrue(row["provider_available"])
            self.assertFalse(row["transport_available"])
            self.assertFalse(row["available"])
            self.assertEqual(row["transport_status"],"unavailable")
            self.assertIn("OpenCode CLI",row["reason"])

    def test_cli_present_preserves_routes_and_level_cap(self):
        rows=self.route_map(cli_all("codex","opencode"))
        self.assertTrue(all(row["available"] and row["transport_available"] for row in rows.values()))
        rows=self.route_map(cli_all("codex","opencode"),level="L1")
        self.assertFalse(rows["free"]["available"])
        self.assertIn("L0",rows["free"]["reason"])
        self.assertTrue(rows["fast"]["available"] and rows["deep"]["available"])

    def test_codex_missing_even_when_provider_ready(self):
        rows=self.route_map(cli_all("opencode"))
        self.assertTrue(rows["standard"]["provider_available"])
        self.assertFalse(rows["standard"]["available"])
        self.assertIn("Codex CLI",rows["standard"]["reason"])

    def test_provider_approval_priorities_preserved(self):
        providers=dict(self.providers)
        providers["deepseek-account"]={"name":"deepseek-account","available":False,"reason":"нет ключа"}
        row=available.route_entry("fast",self.routes["fast"],providers,level="L1",approved=self.approved,cli=cli_all())
        self.assertFalse(row["available"]);self.assertIn("нет ключа",row["reason"])
        self.assertFalse(row["transport_available"])
        row=available.route_entry("fast",self.routes["fast"],self.providers,level="L1",approved=["openai-codex"],cli=cli_all())
        self.assertFalse(row["available"]);self.assertIn("approved_providers",row["reason"])

    def test_unknown_and_http_preserve_provider_decision_but_not_claim_cli(self):
        def never(name): raise AssertionError("non-CLI must not be looked up")
        for worker in (None,"http","future-worker"):
            spec={"worker":worker,"provider":"deepseek-account","billing":"api","max_level":"L1"}
            row=available.route_entry("other",spec,self.providers,level="L1",approved=self.approved,cli=never)
            self.assertTrue(row["available"])
            self.assertIsNone(row["transport_available"])
            self.assertIn("не проверяется",row["reason"])
            text=available.render({"routes":[row],"summary":{"routes_transport_unchecked":1}})
            self.assertIn("[?] other",text);self.assertNotIn("[ok] other",text)

    def test_legacy_noncli_missing_provider_is_explicitly_unknown(self):
        row=available.route_entry("other",{"worker":"http","provider":"unknown","billing":"api","max_level":"L1"},{},level="L1",approved=["unknown"],cli=cli_all())
        self.assertTrue(row["available"])  # legacy non-CLI selection semantics retained
        self.assertIsNone(row["provider_available"]);self.assertIsNone(row["transport_available"])
        self.assertIn("провайдер не подтверждён",row["reason"])
        self.assertIn("[?] other",available.render({"routes":[row]}))

    def test_missing_provider_for_executable_is_not_ready(self):
        row=available.route_entry("fast",self.routes["fast"],{},level="L1",approved=self.approved,cli=cli_all("opencode"))
        self.assertFalse(row["available"]);self.assertIsNone(row["provider_available"])
        self.assertTrue(row["transport_available"])
        self.assertIn("доступ не подтверждён",row["reason"])

    def test_cli_check_exception_is_not_available(self):
        def failed(name):raise OSError("synthetic")
        row=available.route_entry("fast",self.routes["fast"],self.providers,level="L1",approved=self.approved,cli=failed)
        self.assertFalse(row["available"]);self.assertFalse(row["transport_available"])
        self.assertNotIn("synthetic",row["reason"])

    def test_snapshot_probes_once_and_distinguishes_key_from_executor(self):
        calls=[]
        def fake_cli(name):calls.append(name);return name=="codex"
        with tempfile.TemporaryDirectory() as tmp:
            paths=SnapshotTests().write_files(Path(tmp),paid_until="2026-12-30",key="synthetic-key")
            result=available.snapshot(level="L1",today=date(2026,12,11),cli=fake_cli,**paths)
        self.assertEqual(sorted(calls),["codex","opencode"])
        providers={r["name"]:r for r in result["providers"]}
        routes={r["route"]:r for r in result["routes"]}
        self.assertTrue(providers["deepseek-account"]["available"])
        self.assertFalse(routes["fast"]["available"])
        self.assertEqual(result["summary"]["routes_available"],1)
        text=available.render(result)
        self.assertIn("[ok] deepseek-account",text);self.assertIn("[--] fast: исполнитель: OpenCode CLI",text)
        self.assertNotIn("synthetic-key",json.dumps(result,ensure_ascii=False))

    def test_dispatch_cannot_select_cli_missing(self):
        import dispatch
        from unittest.mock import patch
        config={"routes":self.routes}
        estimates={"fast":{"rub":1},"deep":{"rub":1}}
        for names,expected in ((["codex"],False),(["codex","opencode"],True)):
            ready=self.route_map(cli_all(*names),level="L1")
            with patch.object(dispatch,"_route_availability",return_value=ready):
                base=dispatch._candidates("L1",None,100,estimates,config)
                self.assertNotIn("deep", {r["route"] for r in base})
                rows=dispatch._candidates("L1",None,100,estimates,config,extra=("deep",))
            by_name={r["route"]:r for r in rows}
            self.assertTrue(by_name["standard"]["allow"])
            self.assertEqual(by_name["fast"]["allow"],expected)
            self.assertEqual(by_name["deep"]["allow"],expected)
            if not expected:self.assertIn("маршрут недоступен: исполнитель: OpenCode CLI",by_name["fast"]["reason"])
            selected,_,_=dispatch._selection("L1","card","summary","fast",rows)
            self.assertEqual(selected,"fast" if expected else None)

if __name__ == "__main__":
    unittest.main()
