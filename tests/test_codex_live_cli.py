"""Изолированные проверки выбора источника квоты Codex, без сети."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB / "tools"))
import hubtest
import balances


class LiveCLI(unittest.TestCase):
    def setUp(self):
        self.folder = hubtest.RUN_DIR / self._testMethodName
        self.folder.mkdir()
        self.config = self.folder / "economy.yaml"
        self.shim = self.folder / "shim.cmd"
        self.native = self.folder / "codex.exe"
        self.shim.touch()
        self.native.touch()

    def test_default_preserves_shim(self):
        with patch.object(balances, "codex_shim", return_value=self.shim), patch.object(balances.codexbin, "find_codex") as find:
            self.assertEqual(balances.codex_live_command(self.config), ["cmd", "/d", "/c", str(self.shim), "app-server"])
            find.assert_not_called()

    def test_explicit_native_uses_existing_cli(self):
        self.config.write_text("codex_live_cli: native\n", encoding="utf-8")
        with patch.object(balances.codexbin, "find_codex", return_value=str(self.native)), patch.object(balances, "codex_shim") as shim:
            self.assertEqual(balances.codex_live_command(self.config), [str(self.native), "app-server"])
            shim.assert_not_called()

    def test_invalid_and_duplicate_are_closed(self):
        for val in ("codex_live_cli: wrong\n", "codex_live_cli: native\ncodex_live_cli: shim\n"):
            self.config.write_text(val, encoding="utf-8")
            with patch.object(balances.codexbin, "find_codex") as find:
                with self.assertRaises(balances.CodexLiveError):
                    balances.codex_live_command(self.config)
                find.assert_not_called()

    def test_native_missing_is_closed(self):
        self.config.write_text("codex_live_cli: native\n", encoding="utf-8")
        with patch.object(balances.codexbin, "find_codex", return_value=None):
            with self.assertRaises(balances.CodexLiveError):
                balances.codex_live_command(self.config)

    def test_happ_still_required_no_process(self):
        with patch.object(balances, "codex_live_command", return_value=[str(self.native), "app-server"]), patch.object(balances, "happ_listening", return_value=False), patch.object(balances.subprocess, "Popen") as spawn:
            with self.assertRaises(balances.CodexLiveError):
                balances.codex_app_limits()
            spawn.assert_not_called()
