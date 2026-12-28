import hashlib
import json
import tempfile
import sys
import unittest
from pathlib import Path
from test_delegate import DelegateFixture, delegate
import hub
from unittest.mock import patch
from contextlib import contextmanager


class ContextTests(DelegateFixture):
    def make_checkpoint(self, part="", part_id="", legacy=False, bad=None):
        meta, body = hub.read_task(self.task)
        meta["status"] = "RUNNING"
        meta["approved_scope"] = hub.scope_digest(meta, body)
        pointer = f"artifacts/T-0040/{part_id + '/' if part_id else ''}result.md"
        path = self.root / pointer
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture only", encoding="utf-8")
        marker = {"v":1,"part":part_id,"part_hash":hashlib.sha256(part.encode()).hexdigest() if part_id else "",
                  "evidence":[pointer]}
        if bad is not None:
            marker["evidence"] = bad
        tag = f" [handoff:{json.dumps(marker,separators=(',',':'))}]" if not legacy else ""
        body += f"\n## История\n- 2026-12-25 — заметка — Следующий шаг: Verify report · Готово: Stage A · Проверка: 3 tests{tag} [checkpoint:{meta['approved_scope']}]\n"
        return meta, body

    def test_first_run_and_legacy(self):
        meta, body = self.make_checkpoint(legacy=True)
        self.assertIsNone(delegate._checkpoint("T-0040",meta,body,"",""))
        with self.assertRaises(delegate.DelegateError):
            delegate._checkpoint("T-0040",meta,body,"","",True)

    def test_curated_exact_part(self):
        meta, body = self.make_checkpoint("Stage B","stage-b")
        checkpoint = delegate._checkpoint("T-0040",meta,body,"Stage B","stage-b",True)
        self.assertEqual(checkpoint["done"],"Stage A")
        self.assertIn("3 tests", delegate._checkpoint_text(checkpoint))
        self.assertNotIn("fixture only", delegate._checkpoint_text(checkpoint))
        self.assertIsNone(delegate._checkpoint("T-0040",meta,body,"Stage C","stage-c"))
        with self.assertRaises(delegate.DelegateError):
            delegate._checkpoint("T-0040",meta,body,"Changed B","stage-b",True)

    def test_stale_or_invalid(self):
        meta, body = self.make_checkpoint()
        with self.assertRaises(delegate.DelegateError):
            delegate._checkpoint("T-0040",{**meta,"approved_scope":"other"},body,"","")
        with self.assertRaises(delegate.DelegateError):
            delegate._checkpoint("T-0040",meta,body.replace("Stage A","password=abc"),"","")
        with self.assertRaises(delegate.DelegateError):
            delegate._checkpoint("T-0040",meta,body.replace("Stage A","a"*601),"","")
        with self.assertRaises(delegate.DelegateError):
            delegate._checkpoint("T-0040",meta,body.replace("result.md","../result.md"),"","")
        (self.root/"artifacts/T-0040/result.md").unlink()
        with self.assertRaises(delegate.DelegateError):
            delegate._checkpoint("T-0040",meta,body,"","")

    def test_model_policy(self):
        # Entirely synthetic window; default production advice must remain unknown.
        w=200000
        unknown=delegate.context_advice("codex","example-model",measured=1000)
        self.assertEqual(unknown["action"],"checkpoint_at_boundary")
        self.assertIsNone(unknown["effective_window"])
        self.assertIsNone(unknown["ratio"])
        self.assertEqual(unknown["source"],"unknown transport capacity")
        self.assertEqual(delegate.context_advice("codex","example-model",measured=1000,effective_window=w)["action"],"continue")
        self.assertEqual(delegate.context_advice("codex","example-model",measured=140000,effective_window=w)["action"],"checkpoint_at_boundary")
        self.assertEqual(delegate.context_advice("codex","example-model",measured=140000,effective_window=w,checkpoint=True,boundary=True,distinct_stage=True)["action"],"rotate_next_stage")
        self.assertEqual(delegate.context_advice("codex","example-model",measured=140000,effective_window=w,checkpoint=True,boundary=True)["action"],"native_compaction")
        for invalid in (True,0,-1,"200000",1000):
            advice=delegate.context_advice("codex","example-model",measured=1000,effective_window=invalid)
            self.assertEqual(advice["action"],"checkpoint_at_boundary")
            self.assertIsNone(advice["ratio"])
        self.assertEqual(delegate.context_advice("opencode","example-model",measured=140000)["action"],"checkpoint_at_boundary")
        self.assertEqual(delegate.context_advice("codex","example-model",uncertain=True)["action"],"hold")
        self.assertFalse(delegate.context_advice("codex","example-model")["automatic_launch"])

    def test_typed_cache_and_cost(self):
        evt={"usage":{"prompt_tokens":100,"prompt_cache_hit_tokens":70,"prompt_cache_miss_tokens":30,"completion_tokens":5}}
        self.assertEqual(delegate.typed_cache_usage(evt,"http")["cache_hit_tokens"],70)
        evt["usage"]["prompt_tokens"]=101
        self.assertIsNone(delegate.typed_cache_usage(evt,"http"))
        self.assertIsNone(delegate.typed_cache_usage({"text":"100"},"http"))
        old=delegate.cache_comparison(100000,99000,20000,.01,1)
        self.assertLess(old["continue_input"],old["fresh_input"])
        new=delegate.cache_comparison(100000,0,20000,.01,1)
        self.assertGreater(new["continue_input"],new["fresh_input"])

    def test_actual_delegate_plan_and_recheck(self):
        meta,body=self.make_checkpoint()
        with patch.object(hub,"read_task",return_value=(meta,body)):
            plan=delegate.build_plan("T-0040",route_name="standard",task_type="code-change")
            strict_plan=delegate.build_plan("T-0040",route_name="standard",task_type="code-change",continuation=True)
            self.assertEqual(plan["checkpoint_id"],strict_plan["checkpoint_id"])
        self.assertIn("Completed: Stage A",plan["prompt"])
        self.assertNotIn("fixture only",plan["prompt"])
        self.assertTrue(plan["checkpoint_id"])
        self.assertEqual(delegate.execute(plan,execute=False)["executed"],False)
        with patch.object(hub,"read_task",return_value=(meta,body.replace("Stage A","Stage newer"))), patch.object(delegate,"_execute") as call:
            with self.assertRaisesRegex(delegate.DelegateError,"checkpoint changed"):
                delegate.execute(plan,execute=True)
            call.assert_not_called()

    def test_newer_legacy_does_not_reuse_old_state(self):
        meta,body=self.make_checkpoint()
        body += f"- 2026-12-25 — заметка — Следующий шаг: newer · Готово: later · Проверка: later [checkpoint:{meta['approved_scope']}]\n"
        self.assertIsNone(delegate._checkpoint("T-0040",meta,body,"",""))
        with self.assertRaises(delegate.DelegateError):
            delegate._checkpoint("T-0040",meta,body,"","",True)

    def test_actual_checkpoint_command_publishes_marker(self):
        from argparse import Namespace
        meta,body=self.make_checkpoint()
        body=body.split("\n## История")[0]
        with patch.object(hub,"read_task",return_value=(meta,body)),patch.object(hub,"HUB",self.root),patch.object(hub,"_mutate") as mutate,patch.object(hub,"_refresh_panel_tasks"):
            hub.cmd_task_checkpoint(Namespace(task_id="T-0040",reference=hub.task_ref(meta,body),done="Stage A",checked="3 tests",following="Verify report",evidence=["artifacts/T-0040/result.md"],part_id="",part=""))
        note=mutate.call_args.kwargs["note"]
        stored=body+"\n## История\n- 2026-12-25 — заметка — "+note+"\n"
        self.assertEqual(delegate._checkpoint("T-0040",meta,stored,"","",True)["done"],"Stage A")

    def cache_step(self, id, read=10, session="one"):
        return {"type":"step_finish","sessionID":session,
                "part":{"type":"step-finish","id":id,"tokens":{"input":100,"output":9,
                                                                  "cache":{"read":read,"write":5}}}}

    def test_jsonl_to_summary_and_receipt(self):
        http={"provider":"fixture","model":"synthetic","text":"ok","usage":{"prompt_tokens":100,
            "prompt_cache_hit_tokens":70,"prompt_cache_miss_tokens":30,"completion_tokens":5}}
        for worker,events,key,expected in (
            ("http",[http],"cache_usage",{"input_tokens":100,"cache_hit_tokens":70,"cache_miss_tokens":30,"output_tokens":5}),
            ("opencode",[self.cache_step("first"),self.cache_step("second",20)],"last_step_cache_usage",
                {"transport_input_tokens":100,"output_tokens":9,"cache_read_tokens":20,"cache_write_tokens":5})):
            with self.subTest(worker=worker):
                payload="\n".join(json.dumps(x) for x in events)
                path=self.root/"synthetic.jsonl";path.write_text(payload,encoding="utf-8")
                self.assertEqual(delegate.summarize_stdout(path,worker)[key],expected)
                plan=delegate.build_plan("T-0040",route_name="standard",task_type="code-change")
                # Synthetic local subprocess; intentionally bypass route dispatch in private unit test.
                plan.update(worker=worker,command=[sys.executable,"-c","print("+repr(payload)+")"])
                receipt=delegate._execute(plan)
                disk=json.loads((Path(receipt["run_dir"])/"run.json").read_text(encoding="utf-8"))
                self.assertEqual(disk["summary"][key],expected)
                self.assertEqual(disk["next_context_advice"]["cache"],expected)

    def test_cache_uncertain_records_null(self):
        http={"provider":"fixture","model":"synthetic","text":"ok","usage":{"prompt_tokens":100,
            "prompt_cache_hit_tokens":70,"prompt_cache_miss_tokens":30,"completion_tokens":5}}
        path=self.root/"synthetic.jsonl"
        cases=[("http",[http,http]),("http",[http,{"error":"fixture"}]),
            ("opencode",[self.cache_step("one"),self.cache_step("one",99)]),
            ("opencode",[self.cache_step("one"),self.cache_step("two",session="other")]),
            ("opencode",[self.cache_step("one"),{"type":"step_finish","sessionID":"one","part":{"id":"missing"}}]),
            ("opencode",[self.cache_step("one"),{"type":"error"}])]
        for worker,events in cases:
            with self.subTest(worker=worker,events=len(events)):
                path.write_text("\n".join(json.dumps(x) for x in events),encoding="utf-8")
                summary=delegate.summarize_stdout(path,worker)
                self.assertIsNone(summary["cache_usage"])
                self.assertIsNone(summary["last_step_cache_usage"])
        path.write_text(json.dumps(self.cache_step("one"))+"\n{truncated",encoding="utf-8")
        self.assertIsNone(delegate.summarize_stdout(path,"opencode")["last_step_cache_usage"])
        path.unlink()
        self.assertIsNone(delegate.summarize_stdout(path,"http")["cache_usage"])

    def test_preflight_race_and_event_wait(self):
        meta,body=self.make_checkpoint()
        hub.write_task(self.task,meta,body)
        plan=delegate.build_plan("T-0040",route_name="standard",task_type="code-change",continuation=True)
        original=delegate._route_preflight
        def change_then_preflight(*args,**kwargs):
            result=original(*args,**kwargs)
            hub.write_task(self.task,meta,body.replace("Stage A","Stage changed"))
            return result
        with patch.object(delegate,"_route_preflight",side_effect=change_then_preflight), patch.object(delegate,"_execute") as spawn:
            with self.assertRaisesRegex(delegate.DelegateError,"checkpoint changed"):
                delegate.execute(plan,execute=True)
            spawn.assert_not_called()
        hub.write_task(self.task,{**meta,"wait_reason":"external prerequisite"},body)
        with self.assertRaisesRegex(delegate.DelegateError,"waiting"):
            delegate.build_plan("T-0040",route_name="standard",task_type="code-change",continuation=True)

    def test_unchanged_checkpoint_cannot_launch_twice_across_routes(self):
        meta, body = self.make_checkpoint("Stage B", "stage-b")
        hub.write_task(self.task, meta, body)
        plan = delegate.build_plan("T-0040", route_name="standard", task_type="code-change",
                                   part="Stage B", part_id="stage-b", continuation=True)
        effect = self.root / "effect.txt"
        plan["command"] = [sys.executable, "-c",
                           "from pathlib import Path; p=Path(" + repr(str(effect)) + "); p.open('a').write('x')"]
        with patch.object(delegate.Observation, "start"), patch.object(delegate.Observation, "stop"), patch.object(delegate.Observation, "emit"):
            result = delegate.execute(plan, execute=True)
            self.assertTrue(result["executed"])
            marker = delegate._checkpoint_claim_path(plan)
            self.assertEqual(json.loads(marker.read_text(encoding="utf-8"))["run_id"], result["run_id"])
            with patch.object(delegate.subprocess, "Popen") as launch, patch.object(delegate.budget_tool, "reserve") as reserve:
                with self.assertRaisesRegex(delegate.DelegateError, "already claimed"):
                    delegate.execute({**plan, "route": "fast"}, execute=True)
                launch.assert_not_called()
                reserve.assert_not_called()
            self.assertEqual(effect.read_text(), "x")
            # A new curated handoff, after reconciling the original, is a distinct claim.
            updated = body + body.splitlines()[-1].replace("Stage A", "Stage B reconciled") + "\n"
            hub.write_task(self.task, meta, updated)
            fresh = delegate.build_plan("T-0040", route_name="standard", task_type="code-change",
                                        part="Stage B", part_id="stage-b", continuation=True)
            self.assertNotEqual(fresh["checkpoint_id"], plan["checkpoint_id"])
            self.assertFalse(delegate._checkpoint_claim_path(fresh).exists())

    def test_claim_at_launch_boundary_survives_failed_spawn(self):
        meta, body = self.make_checkpoint()
        hub.write_task(self.task, meta, body)
        plan = delegate.build_plan("T-0040", route_name="standard", task_type="code-change", continuation=True)
        plan["_launch_validated"] = True
        with patch.object(delegate.subprocess, "Popen", side_effect=OSError("fixture launch failure")):
            result = delegate._execute(plan)
        self.assertFalse(result["executed"])
        self.assertTrue(delegate._checkpoint_claim_path(plan).exists())
        with patch.object(delegate.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(delegate.DelegateError, "already claimed"):
                delegate.execute(plan, execute=True)
            launch.assert_not_called()

    def test_post_reserve_race_releases_definite_no_launch(self):
        # Offline budget mock and fake route plan, never actually launch.
        meta,body=self.make_checkpoint()
        hub.write_task(self.task,meta,body)
        plan=delegate.build_plan("T-0040",route_name="standard",task_type="code-change",continuation=True)
        plan["_launch_validated"]=True
        plan["preflight"]["budget"]={"amount":1,"cap":100}
        def change(*args,**kwargs):
            hub.write_task(self.task,meta,body.replace("Stage A","Stage changed"))
            return {"allow":True,"entry":{"id":"fixture","amount":1}}
        with patch.object(delegate.budget_tool,"reserve",side_effect=change), patch.object(delegate.budget_tool,"settle",return_value={"allow":True}) as settle, patch.object(delegate.subprocess,"Popen") as spawn:
            result=delegate._execute(plan)
        spawn.assert_not_called()
        self.assertFalse(result["executed"])
        self.assertEqual(result["budget"]["status"],"released")
        self.assertEqual(result["budget"]["actual_rub"],0)
        self.assertEqual(settle.call_args.args[:2],("fixture",0))
        self.assertEqual(result["next_context_advice"]["action"],"hold")

    def test_launch_lock_timeout_releases_definite_no_launch(self):
        meta,body=self.make_checkpoint()
        hub.write_task(self.task,meta,body)
        plan=delegate.build_plan("T-0040",route_name="standard",task_type="code-change",continuation=True)
        plan["_launch_validated"]=True
        plan["preflight"]["budget"]={"amount":1,"cap":100}
        @contextmanager
        def timed_out():
            raise SystemExit("fixture task_write_lock timeout")
            yield
        with patch.object(hub,"task_write_lock",timed_out),patch.object(delegate.budget_tool,"reserve",return_value={"allow":True,"entry":{"id":"fixture","amount":1}}),patch.object(delegate.budget_tool,"settle",return_value={"allow":True}) as settle,patch.object(delegate.subprocess,"Popen") as launch:
            result=delegate._execute(plan)
        launch.assert_not_called()
        self.assertEqual(settle.call_args.args[:2],("fixture",0))
        self.assertFalse(result["executed"])
        self.assertEqual(result["budget"]["status"],"released")
        self.assertEqual(result["next_context_advice"]["action"],"hold")
        self.assertTrue((Path(result["run_dir"])/"run.json").is_file())

    def test_lock_close_failure_after_spawn_keeps_reserve(self):
        meta,body=self.make_checkpoint()
        hub.write_task(self.task,meta,body)
        plan=delegate.build_plan("T-0040",route_name="standard",task_type="code-change",continuation=True)
        plan["_launch_validated"]=True
        plan["preflight"]["budget"]={"amount":1,"cap":100}
        plan["command"]=[sys.executable,"-c","print('local fixture')"]
        @contextmanager
        def close_failed():
            yield
            raise OSError("fixture lock close")
        with patch.object(hub,"task_write_lock",close_failed),patch.object(delegate.budget_tool,"reserve",return_value={"allow":True,"entry":{"id":"fixture","amount":1}}),patch.object(delegate.budget_tool,"settle") as settle:
            result=delegate._execute(plan)
        settle.assert_not_called()
        self.assertTrue(result["executed"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["budget"]["status"],"pending_reconciliation")
        self.assertEqual(result["next_context_advice"]["action"],"hold")
        self.assertEqual(Path(result["stdout"]).read_text(encoding="utf-8").strip(),"local fixture")
