import json, sys, unittest
from pathlib import Path
from decimal import Decimal
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/"tools"))
import model_economics as me
import catalog
import dispatch
import worker_http
import route, gate, delegate
from test_delegate import DelegateFixture
from unittest.mock import patch

class ModelEconomicsTests(unittest.TestCase):
    def test_current_aliases_and_historical_reject(self):
        for alias in ("deepseek-flash","deepseek/deepseek-flash","deepseek-v4-flash","deepseek-v4-flash-vision-exp"):
            self.assertEqual(me.api_model(alias),"deepseek-flash")
        self.assertEqual(me.api_model("deepseek/deepseek-v4-pro"),"deepseek-v4-pro")
        for alias in ("deepseek-chat","deepseek-reasoner","deepseek-pro","another-model","deepseek-v4.1-flash-free"):
            with self.assertRaises(ValueError): me.api_model(alias)

    def test_explicit_body_and_no_hidden_high(self):
        payload=me.bounded_http_payload("deepseek-flash","synthetic",max_tokens=100,task_class="read",weight="light")
        self.assertEqual(payload["thinking"],{"type":"disabled"})
        self.assertNotIn("reasoning_effort",payload)
        payload=me.bounded_http_payload("deepseek-flash","synthetic",max_tokens=100,task_class="review",weight="heavy")
        self.assertEqual(payload["thinking"],{"type":"enabled"})
        self.assertEqual(payload["reasoning_effort"],"low")
        for effort in ("medium","high","max","ultra"):
            with self.assertRaises(ValueError): me.policy("deepseek-flash","read","light",effort,"")
        for tokens in (0,8193,True,-1,1.5):
            with self.assertRaises(ValueError): me.bounded_http_payload("deepseek-flash","synthetic",max_tokens=tokens,task_class="read")
        self.assertNotIn("deepseek-account",worker_http.PROVIDERS)

    def test_pro_scope_and_reason(self):
        for cls,weight,reason in (("read","heavy","risk"),("review","light","risk"),("review","heavy",""),("code-edit","heavy","risk")):
            with self.assertRaises(ValueError): me.policy("deepseek-v4-pro",cls,weight,"low",reason)
        p=me.policy("deepseek-v4-pro","review","heavy","medium","complex independent check")
        self.assertEqual(p["desired_body"]["reasoning_effort"],"high")
        self.assertFalse(p["provider_payload_verified"])
        self.assertEqual(p["legacy_variant"],"high")

    def test_peak_hold_price_and_unknown(self):
        prices=catalog.load_prices()
        self.assertEqual(me.peak_hold_usd("deepseek-flash",1000000,1000000,prices),Decimal("1.5"))
        self.assertEqual(me.peak_hold_usd("deepseek-v4-pro",1000000,1000000,prices),Decimal("5.28"))
        self.assertEqual(prices["deepseek-v4.1-flash-1214"]["output"],1.2)
        self.assertEqual(prices["deepseek-v4-pro-0813"]["output"],3.96)
        for x,y,z in ((-1,10,prices),(10,10,{}),(10,10,{"deepseek-flash":{"currency":"USD","input":0,"output":1}})):
            with self.assertRaises(ValueError): me.peak_hold_usd("deepseek-flash",x,y,z)

    def test_catalog_existing_route_and_pro_gate(self):
        r=catalog.launch_choice("summary","L1","fast","light")
        self.assertEqual((r["selected"],r["effort"]),("deepseek/deepseek-flash","low"))
        self.assertEqual(r["provider_policy"]["desired_mode"],"none")
        self.assertEqual(r["provider_policy"]["legacy_variant"],"low")
        self.assertIsNone(catalog.launch_choice("summary","L2","fast","light")["selected"])
        self.assertIsNone(catalog.launch_choice("code-review","L1","deep","light",effort_reason="risk")["effort"])
        self.assertIsNone(catalog.launch_choice("code-review","L1","deep","heavy")["effort"])
        self.assertEqual(catalog.launch_choice("code-review","L1","deep","heavy",effort_reason="risk")["selected"],"deepseek/deepseek-v4-pro")
        self.assertNotEqual(catalog.choose("summary","L1")["selected"],"deepseek/deepseek-v4-pro")
        self.assertEqual(catalog.launch_choice("code-change","L1","standard","heavy")["effort"],"low")

    def test_no_substring_or_zero_cost_for_unknown_api_model(self):
        prices=catalog.load_prices()
        self.assertIsNone(catalog._price_of("deepseek-flash-unknown",prices))
        self.assertEqual(catalog._price_of("deepseek/deepseek-flash",prices)["input"],.3)
        self.assertIsNone(catalog._cost_index({"access":"api","id":"model"}, {"model":{"input":0,"output":1}}))

    def test_open_code_template_not_active_and_same_body(self):
        cfg=json.loads((ROOT/"config/deepseek-variants.example.json").read_text())
        for model,card in cfg["providers"]["deepseek"]["models"].items():
            self.assertIn(model,(me.FLASH,me.PRO))
            for variant in card["variants"]:
                self.assertEqual(variant["body"],me.thinking_body(variant["id"].split("-",1)[1]))
                self.assertNotIn("max",variant["id"])
        self.assertEqual(dispatch.delegation_hint({"provider":"deepseek-account","model":"deepseek-v4-flash"}),"fast")

class ModelDelegateTests(DelegateFixture):
    def test_fast_alias_is_explicit_low_and_dry_only(self):
        p=delegate.build_plan("T-0040",route_name="fast",task_type="summary",budget_cap=100,money=1,model="deepseek-v4-flash")
        self.assertEqual(p["model"],"deepseek/deepseek-flash")
        self.assertIn("deepseek/deepseek-flash#low",p["command"])
        self.assertFalse(p["model_selection"]["provider_policy"]["provider_payload_verified"])
        self.assertFalse(delegate.execute(p,execute=False)["executed"])

    def test_missing_cli_fails_before_any_worker_or_reserve(self):
        p=delegate.build_plan("T-0040",route_name="fast",task_type="summary",budget_cap=100,money=1)
        with patch.object(delegate.shutil,"which",return_value=None), patch.object(delegate,"_execute") as worker, patch.object(delegate.budget_tool,"reserve") as reserve:
            with self.assertRaises(delegate.DelegateError):
                delegate.execute(p,execute=True)
            worker.assert_not_called()
            reserve.assert_not_called()

    def test_deep_candidate_is_not_enabled_in_route_config(self):
        cfg=route.load_config()
        for kind in ("code-review","acceptance"):
            with self.assertRaises(route.RoutesError):
                route.launch_config(cfg,kind,"deep")
            cfg["types"][kind]["alternatives"]=["deep"]
            alternative=route.launch_config(cfg,kind,"deep")
            self.assertFalse(route.decide(kind,"L2",config=alternative,gate_module=gate)["allow"])
            alternative["approved_providers"]=[]
            self.assertFalse(route.decide(kind,"L1",config=alternative,gate_module=gate)["allow"])
        with self.assertRaises(delegate.DelegateError):
            delegate.build_plan("T-0040",route_name="fast",task_type="summary",budget_cap=0,money=1)


class ProductEconomicsTests(unittest.TestCase):
    def test_portable_export_and_controlled_membership_upgrade(self):
        import importlib.util, shutil, subprocess, tempfile
        spec=importlib.util.spec_from_file_location("product_under_test",ROOT/"scripts/product.py")
        product=importlib.util.module_from_spec(spec);spec.loader.exec_module(product)
        member="tools/model_economics.py"
        names=product.allowed(ROOT)
        added={member,"tools/harness_profile.py","tools/onboard.py"}
        self.assertTrue(added <= set(names))
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve(); new=root/"new"; old=root/"old"; target=root/"target"; previous=root/"previous"
            manifest=product.export(ROOT,new)
            self.assertIn(member,manifest["files"])
            for name in names:
                if name in added:continue
                path=old/name; path.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(new/name,path)
            (old/"tools/catalog.py").write_text("# old synthetic catalog\n",encoding="utf-8")
            (old/"VERSION").write_text("1.0.0",encoding="utf-8")
            for dest in (old,target):
                (dest/"config").mkdir(parents=True,exist_ok=True)
                (dest/"config/product-files.json").write_text(json.dumps({"schema":1,"files":[n for n in names if n not in added]}),encoding="utf-8")
            product.export(old,previous); product.update(target,previous,True)
            untouched=target/"config/owner.json"; untouched.write_bytes(b"private-local-fixture")
            before=(target/"tools/catalog.py").read_bytes()
            with self.assertRaises(ValueError):product.update(target,new,True)
            self.assertEqual((target/"tools/catalog.py").read_bytes(),before)
            self.assertFalse((target/member).exists())
            shutil.copyfile(ROOT/"config/product-files.json",target/"config/product-files.json")
            (target/"tools/catalog.py").write_bytes(b"local-edit")
            with self.assertRaises(ValueError):product.update(target,new,True)
            self.assertFalse((target/member).exists())
            (target/"tools/catalog.py").write_bytes(before)
            self.assertIn(member,product.update(target,new)["files"])
            product.update(target,new,True)
            self.assertFalse(product.update(target,new)["files"])
            self.assertEqual(untouched.read_bytes(),b"private-local-fixture")
            # Fresh interpreter, portable target only. No provider invocation.
            probe=subprocess.run([sys.executable,"-B","-c","import tokenize,sys;sys.path.insert(0,'tools');import model_economics,catalog,delegate,dispatch;assert model_economics.api_model('deepseek-flash')=='deepseek-flash'"],cwd=target,timeout=30,capture_output=True,text=True)
            self.assertEqual(probe.returncode,0,probe.stderr)

    def test_watch_role_only_aggregate_commands(self):
        text=(ROOT/"agents/model-watch.md").read_text(encoding="utf-8")
        for raw in ("storage/spend.json","storage/balances.json","storage/attention.json","storage/model-watch.json"):
            self.assertNotIn(raw,text)
        for command in ("economy.py --json","learn.py stats --json","budget.py status"):
            self.assertIn(command,text)
        self.assertIn("technician",text)
        self.assertIn("L0",text)
        self.assertIn("отдельное согласование",text)
