import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
HUB=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HUB/"tools"))
import hubtest
import gate
import delegate

class ConfidentialityTests(unittest.TestCase):
    def test_local_policy_requires_explicit_known_value(self):
        for malformed in ({}, {"local":"unknown"}, [], {"local":None}):
            self.assertFalse(gate.decide("L3","local",levels={"L3":malformed})[0])
        for valid in ("allowed","preferred","required"):
            self.assertTrue(gate.decide("L3","local",levels={"L3":{"local":valid}})[0])
    def test_policy_floor_and_strict_booleans(self):
        self.assertFalse(gate.decide("L9","cloud",levels={"L9":{"cloud":"allowed"}})[0])
        self.assertFalse(gate.decide("L1","cloud",approved_provider="false")[0])
        self.assertFalse(gate.decide("L2","cloud",transformed="false")[0])
        for level in ("L1","L2","L3","UNKNOWN"):
            self.assertFalse(gate.decide(level,"cloud",approved_provider=True,transformed=True,levels={level:{"cloud":"allowed"}})[0])
        self.assertFalse(gate.decide(None,"local")[0])
    def test_duplicate_policy_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"policy.yaml"
            for text in ("levels:\n  L0:\n    cloud: allowed\n  L0:\n    cloud: forbidden\n","levels:\n  L0:\n    cloud: allowed\n    cloud: forbidden\n","levels:\n  L9:\n    cloud: allowed\n","levels:\n  L0:\n    cloud: allowed\nlevels:\n  L1:\n    cloud: allowed-approved\n"):
                path.write_text(text,encoding="utf-8")
                with self.assertRaises(gate.RoutingError):
                    gate.load_levels(path)
    def test_direct_context_and_secret_shape(self):
        for level in ("L2","L3","L4","UNKNOWN"):
            self.assertFalse(gate.direct_context(level,"synthetic task")[0])
        self.assertTrue(gate.direct_context("L1","synthetic task")[0])
        self.assertFalse(gate.direct_context("L0","x"*(gate.DIRECT_CONTEXT_BYTES+1))[0])
        canary="sk-"+"A"*30
        self.assertFalse(gate.direct_context("L1",canary)[0])
        self.assertNotIn(canary,gate.redact_output("result "+canary))
        quoted = json.dumps({"password":"SYNTHETIC-" + "ONLY-TEST"})
        self.assertFalse(gate.direct_context("L1",quoted)[0])
        self.assertNotIn("SYNTHETIC-ONLY-TEST",gate.redact_output(quoted))
        self.assertNotIn("opaque-body",gate.redact_output("-----BEGIN " + "PRIVATE KEY-----\nopaque-body"))

    def test_database_and_basic_credential_forms_strict_and_context(self):
        import base64
        from secret_scan import find_secrets, redact_secrets
        opaque = "test-" + "opaque/" + "value"
        basic = base64.b64encode(("fixture:" + opaque).encode()).decode()
        uri = "postgresql://" + "fixture:" + opaque.replace("/", "%2F") + "@example.invalid/test"
        cases = [
            ("DB_PASSWORD" + "=" + opaque, opaque),
            ("DB_PASSWORD" + "=" + opaque + ";part,more", opaque + ";part,more"),
            ("AWS_SECRET_ACCESS_KEY" + "='" + opaque + "'", opaque),
            ("DATABASE_URL" + "=" + uri, opaque.replace("/", "%2F")),
            ("Authorization" + ": Basic " + basic, basic),
            (json.dumps({"DB_PASSWORD": opaque}), opaque),
            (json.dumps({"AWS_SECRET_ACCESS_KEY": opaque}), opaque),
            (json.dumps({"DATABASE_URL": uri}), opaque.replace("/", "%2F")),
            ("let DB_PASSWORD = " + repr(opaque), opaque),
            (json.dumps({"authorization": "Basic " + basic}), basic),
        ]
        for text, secret in cases:
            for context in (False, True):
                self.assertTrue(find_secrets(text, context=context))
                self.assertNotIn(secret, redact_secrets(text, context=context))
                self.assertTrue(all(secret not in label for label, line in find_secrets(text, context=context)))
            self.assertFalse(gate.direct_context("L1",text)[0])

    def test_explicit_variable_placeholders_not_credentials(self):
        from secret_scan import find_secrets, redact_secrets
        for text in (
            "DB_PASSWORD" + "=" + "${DB_PASSWORD}",
            "DB_PASSWORD" + "=" + "$env:DB_PASSWORD",
            "AWS_SECRET_ACCESS_KEY" + "=" + "%AWS_SECRET_ACCESS_KEY%",
            json.dumps({"DB_PASSWORD":"<DB_PASSWORD>"}),
            json.dumps({"AWS_SECRET_ACCESS_KEY":"env:AWS_SECRET_ACCESS_KEY"}),
            "DATABASE_URL" + "=" + "${DATABASE_URL}",
            "postgresql://" + "fixture:${DB_PASSWORD}@example.invalid/test",
            "postgresql://fixture@example.invalid/test",
            "Authorization" + ": Basic " + "${AUTH_TOKEN}",
            json.dumps({"authorization":"Basic ${AUTH_TOKEN}"}),
            json.dumps({"password":"${PASSWORD}"}),
        ):
            for context in (False, True):
                self.assertFalse(find_secrets(text,context=context),text)
                self.assertEqual(redact_secrets(text,context=context),text)
            self.assertTrue(gate.direct_context("L1",text)[0])

    def test_dlp_status_is_only_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"dictionary.txt"
            self.assertEqual(gate.dictionary_status(p)["dictionary"],"unavailable")
            for text,mode in (("# DLP-PAUSED","paused"),("# empty","unavailable"),("synthetic-word","configured")):
                p.write_text(text,encoding="utf-8")
                status=gate.dictionary_status(p)
                self.assertEqual(status,{"dictionary":mode,"runtime_verified":False,"direct_cli_covered":False})
    def test_raw_artifact_not_persisted_and_metrics_retained(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/"tasks").mkdir()
            canary="sk-"+"B"*30
            prompt="UNIQUE_PRIVATE_PROMPT"
            body=json.dumps({"text":"result "+canary,"total_tokens":42})
            script="import sys; print("+repr(body)+"); print("+repr(canary)+",file=sys.stderr)"
            plan={"task":"T-9000","route":"fast","worker":"opencode","model":"fixture","level":"L1","type":"summary","cwd":str(root),"timeout":5,"command":[sys.executable,"-c",script],"prompt":prompt,"part":"UNIQUE_PRIVATE_PART","part_id":"","title":"UNIQUE_PRIVATE_TITLE","model_selection":{"why":canary,canary:"nested secret key"},"preflight":{}}
            with patch.object(delegate,"HUB",root),patch.object(delegate,"ARTIFACTS",root/"artifacts"):
                result=delegate._execute(plan)
            self.assertTrue(result["ok"])
            self.assertEqual(result["summary"]["tokens"],42)
            self.assertIsNone(result["confirmed_model"])
            for p in Path(result["run_dir"]).iterdir():
                text=p.read_text(encoding="utf-8")
                for prohibited in (canary,prompt,"UNIQUE_PRIVATE_PART","UNIQUE_PRIVATE_TITLE",script):
                    self.assertNotIn(prohibited,text)
            self.assertIn("[REDACTED]",result["summary"]["final"])
    def test_model_evidence_not_inferred_from_requested(self):
        def summary(obj):
            return delegate.summarize_stdout(io.StringIO(obj),"http")
        event={"provider":"polza","model":"requested","text":"synthetic response","usage":{}}
        self.assertIsNone(summary(json.dumps(event))["confirmed_model"])
        event["confirmed_model"]="sk-"+"C"*30
        self.assertIsNone(summary(json.dumps(event))["confirmed_model"])
        event["confirmed_model"]="provider/reported"
        self.assertIsNone(summary(json.dumps(event))["confirmed_model"])  # requested model not equal to response
        event["model"]="provider/reported"
        self.assertEqual(summary(json.dumps(event))["confirmed_model"],"provider/reported")
        self.assertIsNone(summary(json.dumps({"confirmed_model":"provider/reported"}))["confirmed_model"])
        self.assertIsNone(delegate.summarize_stdout(io.StringIO(json.dumps(event)),"http",expected_provider="zai")["confirmed_model"])
        self.assertIsNone(summary(json.dumps({**event,"text":""}))["confirmed_model"])
        self.assertIsNone(summary(json.dumps(event)+"\n"+json.dumps(event))["confirmed_model"])
        self.assertIsNone(summary("malformed\n"+json.dumps(event))["confirmed_model"])
    def test_redaction_before_fallback_truncation(self):
        token="sk-"+"F"*30
        raw="x"*1990+" "+token
        result=delegate.summarize_stdout(io.StringIO(raw),"codex")
        self.assertNotIn("sk-",result["final"])
    def test_public_plan_omits_credential_keys(self):
        key="sk-"+"D"*30
        value=delegate.public_plan({"model_selection":{key:"value","why":"safe"},key:"outer"})
        self.assertNotIn(key,json.dumps(value))
        self.assertEqual(value["model_selection"]["why"],"safe")
    def test_provider_model_evidence_in_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/"tasks").mkdir()
            event={"provider":"polza","model":"provider/reported","confirmed_model":"provider/reported","text":"synthetic response","usage":{}}
            script="print("+repr(json.dumps(event))+")"
            plan={"task":"T-9000","route":"polza","worker":"http","provider":"polza","model":"requested","level":"L1","type":"summary","cwd":str(root),"timeout":5,"command":[sys.executable,"-c",script],"prompt":"synthetic","part_id":"","preflight":{}}
            with patch.object(delegate,"HUB",root),patch.object(delegate,"ARTIFACTS",root/"artifacts"):
                result=delegate._execute(plan)
            self.assertTrue(result["ok"])
            self.assertEqual(result["confirmed_model"],"provider/reported")
            self.assertEqual(result["model_evidence"],"worker-response")
    def test_route_diagnostic_rejects_unknown_level_or_cap(self):
        import available
        for level,cap in (("UNKNOWN","L1"),("L1",None),("L1","???")):
            self.assertFalse(available.route_entry("test",{"max_level":cap},{},level=level)["available"])
    def test_execute_rechecks_current_card_level(self):
        task={"id":"T-9000","status":"RUNNING","level":"L2"}
        body="synthetic"
        scope=delegate.hub.scope_digest(task,body);task["approved_scope"]=scope
        plan={"task":"T-9000","scope":scope,"level":"L1","prompt":"safe"}
        with patch.object(delegate.hub,"get_task_path"),patch.object(delegate.hub,"read_task",return_value=(task,body)),patch.object(delegate,"_execute") as launch:
            with self.assertRaises(delegate.DelegateError):delegate.execute(plan,execute=True)
            launch.assert_not_called()
if __name__=="__main__":unittest.main()
