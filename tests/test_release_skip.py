"""Synthetic release SKIP integrity tests; no live paths or secrets."""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from argparse import Namespace
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import hubtest  # noqa: F401,E402

spec = importlib.util.spec_from_file_location("release_skip_fixture", ROOT / "scripts" / "build-release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class ReleaseSkipTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.local = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.hub = self.local / "hub"
        self.hub.mkdir()
        (self.hub / ".tmp").mkdir()
        (self.hub / "storage").mkdir()
        self.dest = self.local / "releases"
        self.private = self.local / "secrets"
        self.payload = self.hub / "synthetic.txt"
        self.payload.write_bytes(b"same-length-input-a")
        self.secret = self.hub / ".env"
        self.secret.write_bytes(b"FAKE=zero-secret-fixture-123\n")
        self.salt = self.hub / "storage/.token_salt"
        self.salt.write_bytes(b"synthetic-fixture-not-a-secret\n")
        self.state = self.hub / "storage/release-state.json"
        entries = [(self.payload, "AI-Hub/synthetic.txt")]
        stats = {"hub": {"bytes": self.payload.stat().st_size, "files": 1},
                 "harness": {"bytes": 0, "files": 0}}
        stack.enter_context(patch.multiple(release, HUB=self.hub, STATE_FILE=self.state))
        stack.enter_context(patch.object(release, "release_destinations", return_value=(self.dest, self.private)))
        stack.enter_context(patch.object(release, "collect", return_value=(entries, stats)))
        self.log = stack.enter_context(patch.object(release, "log_line"))
        self.args = Namespace(dest=None, release=None, dry_run=False, force=False,
                              stage=None, keep_stage=False, keep=100)
        self.entries = entries

    def build(self):
        self.assertEqual(release.build(self.args, quiet=True), 0)
        return json.loads(self.state.read_text(encoding="utf8"))

    def paths(self, state):
        return release._release_paths(self.dest, self.private, state["release"])

    def same_metadata_edit(self, path, before, after):
        st = path.stat()
        content = path.read_bytes()
        self.assertIn(before, content)
        path.write_bytes(content.replace(before, after))
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(path.stat().st_mtime_ns, st.st_mtime_ns)
        self.assertEqual(path.stat().st_size, st.st_size)

    def test_valid_complete_unchanged_build_skips(self):
        first = self.build()
        with patch.object(release, "_publish", side_effect=AssertionError("must skip")):
            self.assertEqual(self.build(), first)
        self.assertTrue(self.log.call_args.args[0].startswith("SKIP "))
        # The shared checksum file and manifest contain no private digest.
        hashes = self.paths(first)["sums"].read_text(encoding="utf-8-sig")
        self.assertNotIn(first["private_archive_sha256"], hashes)
        self.assertNotIn("secrets-", hashes)

    def test_same_size_and_mtime_change_in_product_rebuilds(self):
        first = self.build()
        self.same_metadata_edit(self.payload, b"-a", b"-b")
        second = self.build()
        self.assertNotEqual(first["fingerprint"], second["fingerprint"])
        self.assertNotEqual(first["release"], second["release"])

    def test_secrets_override_skip_without_changing_product_fingerprint(self):
        first = self.build()
        self.same_metadata_edit(self.secret, b"123", b"987")
        second = self.build()
        self.assertEqual(first["fingerprint"], second["fingerprint"])
        self.assertNotEqual(first["private_archive_sha256"], second["private_archive_sha256"])
        self.salt.unlink()
        self.assertNotEqual(second["release"], self.build()["release"])

    def test_any_missing_or_corrupted_component_prevents_skip(self):
        current = self.build()
        for key, corrupt in [("full", True), ("sums", False), ("sums", True), ("secret", True),
                             ("secret", False), ("full", False)]:
            with self.subTest(key=key, corrupt=corrupt):
                path = self.paths(current)[key]
                if corrupt:
                    path.write_bytes(b"corrupted")
                else:
                    path.unlink()
                newer = self.build()
                self.assertNotEqual(current["release"], newer["release"])
                if corrupt:
                    self.assertEqual(path.read_bytes(), b"corrupted")
                current = newer

    def test_template_is_expected_when_manifest_present(self):
        (self.hub / "docs").mkdir()
        (self.hub / "docs/TEMPLATE.md").write_text("# synthetic manifest\n", encoding="utf8")

        def template(stage, label, quiet=False):
            target = stage / f"ai-hub-template-{label}.zip"
            release.build_zip(target, self.entries)
            return target

        with patch.object(release, "export_template", side_effect=template):
            one = self.build()
            self.assertEqual(self.build(), one)
            self.paths(one)["template"].unlink()
            self.assertNotEqual(one["release"], self.build()["release"])

    def test_older_state_disallows_skip_and_dry_run_never_reads_secrets(self):
        first = self.build()
        self.state.write_text(json.dumps({k: v for k, v in first.items() if k != "verification_schema"}))
        second = self.build()
        self.assertNotEqual(first["release"], second["release"])
        self.state.write_text("[]", encoding="utf8")
        self.assertNotEqual(second["release"], self.build()["release"])
        self.args.dry_run = True
        with patch.object(release, "_secret_entries", side_effect=AssertionError("no secret reads")):
            self.assertEqual(release.build(self.args, quiet=True), 0)

    def test_input_mutation_during_archive_fails_before_publish(self):
        scan = release.scan_zip

        def changed(*args):
            result = scan(*args)
            self.same_metadata_edit(self.payload, b"-a", b"-b")
            return result

        with patch.object(release, "scan_zip", side_effect=changed):
            with self.assertRaisesRegex(RuntimeError, "изменились"):
                self.build()
        self.assertFalse(self.state.exists())
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.private.exists())
