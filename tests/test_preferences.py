"""Source-bound UX learning. No real task, owner data or provider."""
import sys
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import hubtest
import preferences
import dispatch
import hub
import hubio


class Preferences(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        (self.root/"tasks").mkdir()
        self.number=1000

    def card(self,action="observe",key="ux_density",value="compact",project="a",**overrides):
        self.number+=1
        task=f"T-{self.number}"
        meta=dict(id=task,title="synthetic",status="COMPLETED",project=project,
                  level="L0",scope_version="2",type="code-change",weight="light",**overrides)
        body=f"""## Цель
synthetic

## Критерии готовности
- Проверено на синтетическом экране
- UX preference {action} {key}={value}

## Результат
synthetic accepted

## История
- 2026-12-30 10:00 — постановка согласована (fixture)
- 2026-12-30 11:00 — завершена — критерии готовности сверены (fixture)
"""
        meta["approved_scope"]=hub.scope_digest(meta,body)
        path=self.root/"tasks"/(task+"-fixture.md")
        path.write_text(hubio.format_card(meta,body),encoding="utf-8")
        return task,task+":"+meta["approved_scope"],path

    def put(self,action="observe",key="ux_density",value="compact",project="a",card=None):
        card=card or self.card(action,key,value,project)
        preferences.update(self.root,project,key,value,action,card[0],reference=card[1])
        return card

    def pair(self):
        return self.put(),self.put()

    def test_actual_hub_cli_lifecycle_emits_accepted_source(self):
        import shutil, subprocess
        toolroot=Path(__file__).resolve().parents[1]/"tools"
        dest=self.root/"tools";dest.mkdir()
        for p in toolroot.glob("*.py"):shutil.copy2(p,dest/p.name)
        def cli(*args):
            result=subprocess.run([sys.executable,"-B","-X","utf8",str(dest/"hub.py"),"task",*args],
                cwd=self.root,capture_output=True,text=True,encoding="utf-8",timeout=20)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        cli("new","synthetic UX","--project","general","--level","L0","--type","summary","--weight","light",
            "--goal","synthetic outcome","--rationale","synthetic fixture evidence",
            "--criteria","confirmed synthetic display","--criteria","UX preference observe ux_density=compact")
        [path]=list((self.root/"tasks").glob("T-*.md"))
        meta,body=hubio.read_card(path);task=meta["id"];ref=hub.task_ref(meta,body)
        cli("approve",task,"--ref",ref,"--note","synthetic owner approval")
        cli("start",task,"--ref",ref)
        meta,body=hubio.read_card(path)
        body=body.replace("- [ ]","- [x]")
        hubio.write_card(path,meta,body)
        cli("complete",task,"--ref",ref,"--criteria-checked","--result","synthetic checked","--no-commit")
        preferences.update(self.root,"general","ux_density","compact","observe",task,reference=ref)
        self.assertFalse(preferences.read(self.root,"general")["suggestions"])
        self.assertFalse(preferences.read(self.root,"general")["confirmed"])

    def test_scope_and_confirm_revoke(self):
        a=self.put()
        self.put(card=a)
        self.assertFalse(preferences.read(self.root,"a")["suggestions"])
        b=self.put()
        self.assertEqual(preferences.read(self.root,"a")["confirmed"],[])
        self.assertIn(a[0],preferences.read(self.root,"a")["suggestions"][0])
        self.assertIn(b[0],preferences.read(self.root,"a")["suggestions"][0])
        self.assertFalse(preferences.read(self.root,"b")["suggestions"])
        decision=self.put("confirm")
        self.assertEqual(preferences.read(self.root,"a")["confirmed"],["Компактная компоновка"])
        self.assertFalse(preferences.read(self.root,"a",include_ux=False)["confirmed"])
        self.put("revoke")
        self.assertFalse(preferences.read(self.root,"a")["confirmed"])
        self.assertFalse(preferences.read(self.root,"a")["suggestions"])
        for old in (a,b):
            with self.assertRaises(ValueError):self.put(card=old)
        self.pair()
        with self.assertRaises(ValueError):self.put("confirm",card=decision)
        self.put("confirm")
        self.assertTrue(preferences.read(self.root,"a")["confirmed"])

    def test_unapproved_fake_scope_wrong_project_and_reopen(self):
        with self.assertRaises(ValueError):
            preferences.update(self.root,"a","ux_density","compact","observe","T-9999",reference="T-9999:"+"a"*64)
        a=self.card()
        with self.assertRaises(ValueError):self.put(project="b",card=a)
        with self.assertRaises(ValueError):self.put(card=(a[0],a[0]+":"+"a"*64,a[2]))
        self.put(card=a);b=self.put();self.put("confirm")
        meta,body=hubio.read_card(a[2]);meta["status"]="RUNNING"
        a[2].write_text(hubio.format_card(meta,body),encoding="utf-8")
        self.assertFalse(preferences.read(self.root,"a")["confirmed"])
        meta["status"]="COMPLETED"
        body += "- 2026-12-30 11:01 — постановка согласована (fixture)\n- 2026-12-30 11:02 — завершена — критерии готовности сверены (fixture)\n"
        a[2].write_text(hubio.format_card(meta,body),encoding="utf-8")
        self.assertFalse(preferences.read(self.root,"a")["confirmed"])

    def test_contradiction_and_distinct_owner_decision(self):
        a=self.put()
        with self.assertRaises(ValueError):self.put("confirm",card=a)
        with self.assertRaises(ValueError):self.put("confirm")
        self.put();self.put("confirm")
        self.put(value="spacious")
        result=preferences.read(self.root,"a")
        self.assertFalse(result["confirmed"]);self.assertFalse(result["suggestions"])
        self.assertTrue(result["conflicts"])
        with self.assertRaises(ValueError):self.put("confirm",value="spacious")

    def test_ambiguous_source_unchecked_criteria_and_no_raw_text(self):
        a=self.card();duplicate=self.root/"tasks"/(a[0]+".md")
        duplicate.write_bytes(a[2].read_bytes())
        with self.assertRaises(ValueError):self.put(card=a)
        duplicate.unlink()
        meta,body=hubio.read_card(a[2]);body=body.replace("критерии готовности сверены","не проверено")
        a[2].write_text(hubio.format_card(meta,body),encoding="utf-8")
        with self.assertRaises(ValueError):self.put(card=a)
        self.pair();self.put("confirm")
        ledger=(self.root/preferences.FILE).read_text(encoding="utf-8")
        for raw in ("synthetic accepted","Проверено на синтетическом экране","(fixture)","постановка согласована"):
            self.assertNotIn(raw,ledger)
        with self.assertRaises(ValueError):
            preferences.update(self.root,"a","budget","100","confirm","T-1004",reference="T-1004:"+"a"*64)

    def test_unchecked_or_noncanonical_completion_rejected(self):
        a=self.card()
        meta,body=hubio.read_card(a[2])
        body=body.replace("## Результат","## Чек-лист\n- [ ] synthetic\n\n## Результат")
        a[2].write_text(hubio.format_card(meta,body),encoding="utf-8")
        with self.assertRaises(ValueError):self.put(card=a)
        a=self.card()
        meta,body=hubio.read_card(a[2]);body=body.replace(" — "," - ")
        a[2].write_text(hubio.format_card(meta,body),encoding="utf-8")
        with self.assertRaises(ValueError):self.put(card=a)

    def test_legacy_preserved_but_unverified_inert(self):
        path=self.root/preferences.FILE;path.parent.mkdir(parents=True)
        old="updated: 2026-01-01\n| 2026-01-01 | a | language | ru | confirm | T-9999 |\n"
        path.write_text(old,encoding="utf-8")
        self.assertFalse(preferences.read(self.root,"a")["confirmed"])
        self.put()
        self.assertIn("| a | language | ru | confirm | T-9999 |",path.read_text(encoding="utf-8"))

    def test_malformed_ledger_and_bound(self):
        self.pair();self.put("confirm")
        path=self.root/preferences.FILE
        path.write_text(path.read_text(encoding="utf-8")+"| malformed |\n",encoding="utf-8")
        self.assertFalse(preferences.read(self.root,"a")["confirmed"])
        with self.assertRaises(ValueError):self.put()
        path.write_text("x"*(preferences.MAX_BYTES+1),encoding="utf-8")
        self.assertFalse(preferences.read(self.root,"a")["confirmed"])

    def test_choice_is_advisory_only(self):
        card=(Path("fake"),dict(id="T-9000",title="synthetic",type="plan",
                                 status="RUNNING",level="L1"),"## Цель\nsynthetic\n## Критерии готовности\n- check")
        with patch.object(dispatch,"_read",return_value=card), \
             patch.object(dispatch,"_route_availability",return_value={}), \
             patch.object(dispatch.route_tool,"codex_status",return_value={}):
            with patch.object(preferences,"read",return_value={}) as read:
                before=dispatch.build_brief("T-9000",include_economy=False)
                self.assertFalse(read.call_args.kwargs["include_ux"])
            with patch.object(preferences,"read",return_value={"confirmed":["Компактная компоновка"]}), \
                 patch.object(dispatch,"_skills_for",return_value=[{"name":"web-ui-audit","level":"L0","cost":"free","description":"synthetic","rel":"skills/web-ui-audit/SKILL.md"}]):
                after=dispatch.build_brief("T-9000",include_economy=False)
        self.assertIn("Компактная компоновка",dispatch.render_brief(after))
        for key in ("level","criteria","budget_left","selected_route","ready"):
            self.assertEqual(before[key],after[key])
