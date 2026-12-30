"""Проверки поставки без рабочего профиля, Git, облака и пользовательских данных."""
import importlib.util
import json
from pathlib import Path
import sys
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "scripts"))
import hubtest  # noqa: F401
import product

spec = importlib.util.spec_from_file_location("release_under_test", ROOT / "scripts/build-release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class ProductTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.src, self.dst = root / "src", root / "dst"
        self.one, self.two = root / "one", root / "two"
        self.names = ["tools/core.py", "plugins/test/client.js"]
        for folder in self.src, self.dst:
            write(folder, "config/product-files.json", json.dumps({"schema": 1, "files": self.names}))
            write(folder, "tasks/personal.md", "личное")
        for version, package in (("1", self.one), ("2", self.two)):
            write(self.src, "VERSION", version)
            for name in self.names:
                write(self.src, name, version)
            product.export(self.src, package)

    def test_update_and_restore(self):
        self.assertFalse((self.one / "tasks").exists())
        self.assertEqual(product.update(self.dst, self.one)["files"], self.names)
        self.assertFalse((self.dst / self.names[0]).exists())
        for package, version in ((self.one, "1"), (self.two, "2"), (self.one, "1")):
            product.update(self.dst, package, True)
            self.assertEqual((self.dst / self.names[0]).read_text(encoding="utf-8"), version)
            self.assertEqual((self.dst / "tasks/personal.md").read_text(encoding="utf-8"), "личное")
            self.assertFalse(product.update(self.dst, package)["files"])

        product.update(self.dst, self.one, True)
        log = json.loads((self.dst / product.STATE).read_text(encoding="utf-8"))["history"]
        self.assertEqual([step["to"] for step in log], ["1", "2", "1"])
        self.assertEqual(log[-1]["changed"], self.names)

    def test_local_change_blocks_whole_update(self):
        product.update(self.dst, self.one, True)
        write(self.dst, self.names[1], "local")
        with self.assertRaisesRegex(ValueError, "Конфликт"):
            product.update(self.dst, self.two, True)
        self.assertEqual((self.dst / self.names[0]).read_bytes(), b"1")

    def test_hash_and_paths(self):
        write(self.two, self.names[1], "broken")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            product.update(self.dst, self.two, True)
        self.assertFalse((self.dst / self.names[0]).exists())
        for path in ("../other.py", "tools/../tasks/user.py", "tasks/personal.py", "tools/.env",
                     "knowledge/facts/owner-format.md", "knowledge/facts/owner-format.lock",
                     "knowledge/facts/owner-format.fixture.tmp"):
            write(self.src, "config/product-files.json", json.dumps({"schema": 1, "files": [path]}))
            with self.assertRaises(ValueError):
                product.allowed(self.src)

    def test_restore_on_write_error(self):
        product.update(self.dst, self.one, True)
        original = product.replace

        def fail(path, data):
            if path.name == "client.js":
                raise OSError("fixture")
            original(path, data)

        with patch.object(product, "replace", side_effect=fail), self.assertRaises(OSError):
            product.update(self.dst, self.two, True)
        self.assertFalse(product.update(self.dst, self.one)["files"])

    def test_private_release_local_only(self):
        config = self.dst / "config/backup.json"
        backup = self.dst.parent / "safe-backup"
        write(self.dst, "config/backup.json", json.dumps({"destination": str(backup)}))
        with patch.object(release, "HUB", self.dst), patch.object(release, "BACKUP_CONFIG", config):
            self.assertEqual(release.release_destinations(),
                             (backup / "AI-Hub-private-releases", backup / "AI-Hub-secrets"))
            with patch.object(release, "collect") as collect, self.assertRaises(RuntimeError):
                release.build(SimpleNamespace(dest=self.dst, release=None))
            collect.assert_not_called()

    def test_local_identifiers_rejected(self):
        write(self.src, self.names[0], "example@example.invalid")
        with self.assertRaisesRegex(ValueError, "личные данные"):
            product.export(self.src, self.src / "package")

    def test_shared_canary_scans_and_no_value_leak(self):
        from secret_scan import find_secrets, redact_secrets
        import commits
        prefixes = ("sk-", "ghp_", "github_pat_", "xoxb-", "AIza", "glpat-", "hf_", "npm_")
        for prefix in prefixes:
            value = prefix + "A9b2" * 10
            with self.subTest(prefix=prefix):
                self.assertTrue(find_secrets(value))
                self.assertNotIn(value, str(commits.secret_findings(value)))
                self.assertNotIn(value, redact_secrets(value))
                write(self.src, self.names[0], value)
                package = self.src / "blocked"
                with self.assertRaises(ValueError) as err:
                    product.export(self.src, package)
                self.assertNotIn(value, str(err.exception))
                self.assertFalse(package.exists())
        key = "-----BEGIN " + "PRIVATE KEY-----\nopaque body"
        self.assertNotIn("opaque body", redact_secrets(key))
        value = "SYNTHETIC-ONLY-TEST with spaces"
        text = json.dumps({"password": value})
        self.assertTrue(find_secrets(text, context=True))
        self.assertNotIn(value, redact_secrets(text, context=True))
        self.assertTrue(find_secrets(text))
        self.assertNotIn(value, redact_secrets(text))
        self.assertFalse(find_secrets(json.dumps({"api_key": "${SYNTHETIC_KEY}"})))
        self.assertFalse(find_secrets('headers={"Authorization":"Bearer "+key}'))
        write(self.src, self.names[0], json.dumps({"api_key": "syntheticOpaque" + "a"*20}))
        with self.assertRaisesRegex(ValueError, "секрет"):
            product.export(self.src, self.src / "opaque-blocked")


    def test_explicit_database_auth_forms_block_export_and_commit_scan(self):
        import base64
        import commits
        value = "test-" + "opaque-" + "value"
        basic = base64.b64encode(("fixture:" + value).encode()).decode()
        for text, secret in (
            ("DB_PASSWORD" + "=" + value, value),
            ("AWS_SECRET_ACCESS_KEY" + "=" + value, value),
            ("DATABASE_URL" + "=postgresql://" + "fixture:" + value + "@example.invalid", value),
            ("Authorization" + ": Basic " + basic, basic),
        ):
            findings = commits.secret_findings(text)
            self.assertTrue(findings)
            self.assertNotIn(secret,str(findings))
            write(self.src, self.names[0], text)
            package = self.src / "blocked"
            with self.assertRaises(ValueError) as err:
                product.export(self.src, package)
            self.assertNotIn(secret,str(err.exception))
            self.assertFalse(package.exists())
        write(self.src,self.names[0],"DB_PASSWORD" + "=${DB_PASSWORD}")
        self.assertFalse(commits.secret_findings("DB_PASSWORD" + "=${DB_PASSWORD}"))
        product.export(self.src,self.src/"placeholder-ok")

    def test_import_rejects_secret_even_if_hash_matches(self):
        token = "sk-" + "A9b2" * 10
        write(self.one, self.names[0], token)
        index = json.loads((self.one / product.INDEX).read_text(encoding="utf-8"))
        index["files"][self.names[0]] = product.digest(token.encode())
        write(self.one, product.INDEX, json.dumps(index))
        with self.assertRaisesRegex(ValueError, "секрет"):
            product.update(self.dst, self.one, True)
        self.assertFalse((self.dst / self.names[0]).exists())

    def test_real_product_inventory(self):
        names = product.allowed(ROOT)
        self.assertNotIn("harness/desktop/cordis.patch.yml", names)
        self.assertIn("plugins/continue-chat/client.js", names)
        self.assertIn("tools/secret_scan.py", names)
        self.assertTrue(all((ROOT / name).is_file() for name in names))

    def test_real_product_export_import_reserve(self):
        package = self.src.parent / "real-package"
        manifest = product.export(ROOT, package)
        modules = ("safe_reserve", "bounded", "gateway_transport", "gateway_receipt", "worker", "worker_http", "gate", "learn", "secret_scan")
        for module in modules:
            self.assertIn(f"tools/{module}.py", manifest["files"])
        self.assertNotIn("config/auto-reserve.json", manifest["files"])
        self.assertFalse((package / "input").exists())
        script = ("import sys; from pathlib import Path; "
                  "sys.path.insert(0, str(Path('tools').resolve())); "
                  "import worker,safe_reserve,bounded,gateway_transport,gateway_receipt,worker_http,gate,learn,secret_scan; "
                  "assert all(Path(sys.modules[n].__file__).parent == Path('tools').resolve() "
                  "for n in ('worker','safe_reserve','bounded','gateway_transport','gateway_receipt','worker_http','gate','learn','secret_scan'))")
        result = subprocess.run([sys.executable, "-I", "-B", "-c", script], cwd=package,
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_manifest_change_still_blocks_update(self):
        product.update(self.dst, self.one, True)
        write(self.dst, "config/product-files.json",
              json.dumps({"schema": 1, "files": [*self.names, "tools/new.py"]}))
        before = (self.dst / product.STATE).read_bytes()
        with self.assertRaisesRegex(ValueError, "Состав пакета"):
            product.update(self.dst, self.two, True)
        self.assertEqual((self.dst / product.STATE).read_bytes(), before)
        self.assertEqual((self.dst / self.names[0]).read_bytes(), b"1")

    def test_staging_is_fresh_and_local(self):
        with patch.object(release, "HUB", self.dst):
            stage = release.staging_dir()
            self.assertEqual(stage.parent, self.dst / ".tmp")
            with self.assertRaises(FileExistsError):
                release.staging_dir(stage)
            with self.assertRaises(RuntimeError):
                release.staging_dir(self.src)
