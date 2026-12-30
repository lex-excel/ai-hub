import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'integrations/web-panel'))
import role_execution as re
import role_signal

class ExecutionFixture(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        for folder in ('storage','agents','tasks','plans'):(self.root/folder).mkdir()
        (self.root/'agents/office.json').write_text(json.dumps([{'id':'analyst','name':'Analyst','source':'role'},{'id':'model-watch','name':'Models','source':'role'},{'id':'backup','name':'Backup','source':'backup'}]),encoding='utf-8')
        for t in ('T-0100','T-0101'):
            (self.root/'tasks'/f'{t}-fixture.md').write_text(f'---\nid: {t}\nstatus: RUNNING\n---\nsynthetic body',encoding='utf-8')
        (self.root/'plans/P-0100-fixture.md').write_text('---\nid: P-0100\ntasks: T-0100, T-0101\n---\nsynthetic',encoding='utf-8')
        self.now=2000000
    def emit(self,phase,**kwargs):
        with patch.object(re,'clock',return_value=self.now):
            return re.attest(self.root,phase,evidence='callback' if phase in re.TERMINAL else 'observed-running',observed_at=self.now,**kwargs)
    def read(self):return re.read_executions(self.root,{'analyst','model-watch'},self.now)
    def start(self,role='analyst',task='T-0100',**kwargs):return self.emit('start',role=role,task=task,**kwargs)
    def merge_registry(self):
        path=self.root/'agents/office.json'
        path.write_text(json.dumps([
            {'id':'analyst','name':'Analyst','source':'role'},
            {'id':'technician','name':'Sysadmin','source':'role',
             'legacy_roles':['model-watch','backup'],
             'capabilities':['technician','model-watch','backup']}
        ]),encoding='utf-8')

    def test_merged_role_preserves_exact_old_execution_and_separate_streams(self):
        old=self.start(role='model-watch',client='dot')
        raw=re.event_path(self.root,old).read_bytes()
        self.merge_registry()
        self.now+=1
        with self.assertRaises(ValueError):self.start(role='model-watch')
        with self.assertRaises(ValueError):self.start(role='backup')
        actual=self.start(role='technician',client='dot')
        rows,status=re.read_executions(self.root,{'analyst','technician'},self.now)
        self.assertEqual(status,'ok')
        self.assertEqual({r['source_role'] for r in rows['technician']},{'model-watch','technician'})
        self.assertTrue(all(r['role']=='technician' and r['reported_active'] for r in rows['technician']))
        self.assertEqual(raw,re.event_path(self.root,old).read_bytes())
        self.now+=1
        self.emit('heartbeat',execution=old)
        self.assertEqual(json.loads(re.event_path(self.root,old).read_text())['role'],'model-watch')
        self.now+=1
        self.emit('done',execution=old)
        rows,status=re.read_executions(self.root,{'analyst','technician'},self.now)
        self.assertEqual(status,'ok')
        self.assertEqual({r['source_role'] for r in rows['technician'] if r['reported_active']},{'technician'})
        with self.assertRaises(ValueError):self.emit('heartbeat',execution=old)

    def test_merged_projection_source_health_independent(self):
        self.merge_registry()
        with patch.object(role_signal,'scheduled_source',side_effect=lambda root,role:
            {'role':role,'phase':'start' if role=='model-watch' else 'unknown','source':'role-v1'}), \
            patch('backup_run.backup',return_value={'role':'backup','phase':'error','source':'local-copy'}):
            rows=role_signal.snapshot(self.root,include_dot=False)
        self.assertEqual({r['role'] for r in rows},{'analyst','technician'})
        row=next(r for r in rows if r['role']=='technician')
        self.assertEqual(row['phase'],'unknown')
        self.assertEqual({x['source_role']:x['phase'] for x in row['capabilities']},
                         {'technician':'unknown','model-watch':'start','backup':'error'})
        self.assertEqual(row['executions'],[])

    def test_merged_invalid_aliases_reject_without_relaxing_backup(self):
        old=self.start(role='model-watch')
        self.merge_registry()
        p=re.event_path(self.root,old)
        event=json.loads(p.read_text());event['role']='backup';p.write_text(json.dumps(event))
        rows,status=re.read_executions(self.root,{'analyst','technician'},self.now)
        self.assertEqual(status,'partial');self.assertEqual(rows['technician'],[])
        registry=self.root/'agents/office.json'
        rows=json.loads(registry.read_text());rows[1]['legacy_roles']=['model-watch','danger']
        registry.write_text(json.dumps(rows))
        self.assertEqual(re.read_executions(self.root,{'analyst','technician'},self.now)[1],'unavailable')
        with self.assertRaises(ValueError):self.start(role='technician')

    def test_role_reported_state_survives_staleness_and_terminal_view(self):
        first=self.start(client="codex")
        self.now+=re.TTL_MS+1
        rows,status=self.read();self.assertEqual(status,"ok")
        self.assertEqual((rows["analyst"][0]["freshness"],rows["analyst"][0]["reported_active"]),("stale",True))
        second=self.start(client="codex")
        self.now+=1
        self.emit("done",execution=first)
        rows,status=self.read();self.assertEqual(sum(r["reported_active"] for r in rows["analyst"]),1)
        self.assertTrue(any(r["phase"]=="start" and r["reported_active"] for r in rows["analyst"]))
        self.now+=re.TTL_MS+1
        third=self.start(client="codex")
        self.now+=1;self.emit("done",execution=third)
        self.now+=re.TERMINAL_VIEW_MS+1
        rows,status=self.read();self.assertEqual(status,"ok")
        self.assertFalse(any(r["reported_active"] for r in rows["analyst"]))
    def test_role_reported_state_is_separate_per_provider_and_task(self):
        self.start(client="codex");self.start(client="deepseek");self.start(task="T-0101",client="codex")
        self.now+=re.TTL_MS+1
        rows,status=self.read()
        self.assertEqual(status,"ok");self.assertEqual(sum(r["reported_active"] for r in rows["analyst"]),3)

    def test_dot_clock_read_inside_writer_lock(self):
        from contextlib import contextmanager
        original=re.exclusive
        @contextmanager
        def delayed(path):
            with original(path):
                self.now+=100
                yield
        with patch.object(re,'clock',side_effect=lambda:self.now),patch.object(re,'exclusive',side_effect=delayed):
            re.attest_dot(self.root,'start',task='T-0100')
        rows,status=re.read_dot_attempts(self.root,self.now)
        self.assertEqual(status,'ok')
        self.assertEqual(rows[0]['heartbeat'],self.now)

    def test_dot_reported_status_survives_freshness_and_terminal_history(self):
        def emit(phase, **kwargs):
            with patch.object(re,'clock',return_value=self.now):
                return re.attest_dot(self.root,phase,**kwargs)
        older=emit('start',task='T-0100')
        self.now+=re.TTL_MS+1
        rows,status=re.read_dot_attempts(self.root,self.now)
        self.assertEqual(status,'ok')
        self.assertEqual((rows[0]['freshness'],rows[0]['reported_active']),('stale',True))
        newer=emit('start',task='T-0100')
        self.now+=1
        emit('done',attempt=older)  # a late callback must not stop the newer attempt
        rows,status=re.read_dot_attempts(self.root,self.now)
        self.assertEqual(status,'ok')
        self.assertEqual(sum(x['reported_active'] for x in rows),1)
        self.assertTrue(any(x['phase']=='start' and x['reported_active'] for x in rows))
        self.now+=re.TTL_MS+1
        newest=emit('start',task='T-0100')
        self.now+=1
        emit('done',attempt=newest)
        self.now+=re.TERMINAL_VIEW_MS+1
        rows,status=re.read_dot_attempts(self.root,self.now)
        self.assertEqual(status,'ok')
        self.assertEqual(len(rows),1)  # older stale start still exists, but must stay inactive
        self.assertFalse(rows[0]['reported_active'])

    def test_dot_standalone_reported_status_until_explicit_end(self):
        with patch.object(re,'clock',return_value=self.now):
            attempt=re.attest_dot(self.root,'start')
        self.now+=re.TERMINAL_VIEW_MS+1
        rows,status=re.read_dot_attempts(self.root,self.now)
        self.assertEqual(status,'ok')
        self.assertTrue(rows[0]['reported_active'])
        self.assertEqual(rows[0]['freshness'],'stale')
        with patch.object(re,'clock',return_value=self.now):
            re.attest_dot(self.root,'error',attempt=attempt)
        rows,status=re.read_dot_attempts(self.root,self.now)
        self.assertFalse(rows[0]['reported_active'])

    def test_parallel_roles_and_immutable_metadata(self):
        one=self.start(plan='P-0100',client='dot'); two=self.start(task='T-0101',client='codex')
        self.assertNotEqual(one,two)
        rows,status=self.read(); self.assertEqual(status,'ok')
        self.assertEqual({r['task_id'] for r in rows['analyst']},{'T-0100','T-0101'})
        self.assertTrue(all(r['freshness']=='fresh' and 'execution' not in r and r['execution_id'] not in (one,two) for r in rows['analyst']))
        self.now+=1000
        with self.assertRaises(ValueError):self.emit('heartbeat',execution=one,task='T-0101')
        self.emit('heartbeat',execution=one); self.emit('done',execution=two)
        rows,_=self.read(); self.assertEqual({r['phase'] for r in rows['analyst']},{'heartbeat','done'})
        with self.assertRaises(ValueError):self.emit('heartbeat',execution=two)
    def test_stale_cannot_revive_but_actual_terminal(self):
        one=self.start();self.now+=re.TTL_MS
        self.assertEqual(self.read()[0]['analyst'][0]['freshness'],'stale')
        with self.assertRaises(ValueError):self.emit('heartbeat',execution=one)
        self.emit('error',execution=one);self.assertEqual(self.read()[0]['analyst'][0]['freshness'],'terminal')
        self.now+=re.TERMINAL_VIEW_MS;self.assertEqual(self.read()[0]['analyst'],[])
        self.assertTrue(re.event_path(self.root,one).exists())
    def test_wrong_evidence_old_future_and_unverified_client(self):
        for kwargs in ({'evidence':'callback','observed_at':self.now},{'evidence':'observed-running','observed_at':self.now-30001},{'evidence':'observed-running','observed_at':self.now+1}):
            with patch.object(re,'clock',return_value=self.now),self.assertRaises(ValueError):re.attest(self.root,'start',role='analyst',task='T-0100',**kwargs)
        for role in ('backup','dot-work','unknown','../analyst'):
            with self.assertRaises(ValueError):self.start(role=role)
        with self.assertRaises(ValueError):self.start(client='private-session-name')
        with self.assertRaises(ValueError):self.start(task='T-9999')
        with self.assertRaises(ValueError):self.start(plan='P-9999')
        with self.assertRaises(ValueError):self.emit('heartbeat',execution='../unsafe')
    def test_ambiguous_and_wrong_link_not_published(self):
        one=self.start(plan='P-0100'); path=(self.root/'tasks/T-0100-copy.md');path.write_text('---\nid: T-0100\n---\n',encoding='utf-8')
        self.assertEqual(self.read()[1],'partial');self.assertEqual(self.read()[0]['analyst'],[])
        with self.assertRaises(ValueError):self.start()
        self.now+=1000
        with self.assertRaises(ValueError):self.emit('heartbeat',execution=one)
        path.unlink();(self.root/'plans/P-0100-fixture.md').write_text('---\nid: P-0100\ntasks: T-0101\n---\n',encoding='utf-8')
        self.assertEqual(self.read()[1],'partial')
        with self.assertRaises(ValueError):self.start(plan='P-0100')
    def test_invalid_event_duplicate_fields_and_limit(self):
        one=self.start(); p=re.event_path(self.root,one)
        s=p.read_text();p.write_text(s.replace('"source":','"source":"bad","source":'),encoding='utf-8')
        rows,status=self.read();self.assertEqual(status,'partial');self.assertEqual(rows['analyst'],[])
        with patch.object(re,'MAX_FILES',1),self.assertRaises(ValueError):self.start(task='T-0101')
        self.assertTrue(p.exists())
    def test_hardlink_rejected(self):
        one=self.start();p=re.event_path(self.root,one)
        try:os.link(p,p.with_suffix('.copy'))
        except OSError:self.skipTest('hard links unavailable')
        self.assertEqual(self.read()[1],'partial')
        self.now+=1000
        with self.assertRaises(OSError):self.emit('heartbeat',execution=one)
    def test_panel_keeps_scheduled_and_dot_signals(self):
        one=self.start(role='model-watch',task='T-0100')
        folder=self.root/'storage/role-signals'
        scheduled=dict(source='role-v1',role='model-watch',execution='a'*32,phase='done',started=self.now,heartbeat=self.now,task_id=None,plan_id=None)
        (folder/'model-watch.json').write_text(json.dumps(scheduled),encoding='utf-8')
        dot=dict(scheduled,source='coordinator-report',role='dot-work',phase='start')
        (folder/'dot-work.json').write_text(json.dumps(dot),encoding='utf-8')
        with patch.object(re,'clock',return_value=self.now),patch.object(role_signal.time,'time',return_value=self.now/1000):
            rows=role_signal.snapshot(self.root)
        model=next(r for r in rows if r['role']=='model-watch'); self.assertEqual(model['phase'],'done');self.assertEqual(model['executions'][0]['phase'],'start');self.assertEqual(model['executions_status'],'ok')
        dot=next(r for r in rows if r['role']=='dot-work');self.assertNotIn('executions',dot);self.assertNotIn('execution',dot)
    def test_missing_folder_not_active(self):
        rows,status=self.read();self.assertEqual(status,'ok');self.assertFalse(any(rows.values()))


    def test_same_millisecond_terminal_and_duplicate_callback(self):
        one=self.start();self.emit('done',execution=one)
        self.assertEqual(self.read()[0]['analyst'][0]['phase'],'done')
        with self.assertRaises(ValueError):self.emit('done',execution=one)

    def test_both_shared_modules_exact(self):
        self.assertEqual((ROOT/'tools/role_execution.py').read_bytes(),(ROOT/'integrations/web-panel/role_execution.py').read_bytes())

    def test_registry_duplicates_and_unsafe_directory(self):
        one=self.start(); info=self.root/'agents/office.json'; old=info.read_text()
        profiles=json.loads(old); profiles.append(profiles[0]);info.write_text(json.dumps(profiles),encoding='utf-8')
        self.assertEqual(self.read()[1],'unavailable')
        with self.assertRaises(ValueError):self.start()
        info.write_text(old,encoding='utf-8')
        original=re.checked
        def reject(path,directory=False):
            if path==self.root/'storage/role-signals':raise OSError('unsafe fixture directory')
            return original(path,directory)
        with patch.object(re,'checked',side_effect=reject):self.assertEqual(self.read()[1],'unavailable')
        self.assertTrue(re.event_path(self.root,one).exists())


    def test_portable_product_and_snapshot_web_import(self):
        import importlib.util,subprocess
        def module(name,path):
            spec=importlib.util.spec_from_file_location(name,path); m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
        product=module('role_product',ROOT/'scripts/product.py')
        names=set(product.allowed(ROOT))
        expected={'tools/role_execution.py','integrations/web-panel/role_execution.py'}
        self.assertTrue(expected<=names)
        out=self.root/'portable';manifest=product.export(ROOT,out)
        self.assertTrue(expected<=set(manifest['files']))
        probe=subprocess.run([sys.executable,'-B','-c',"import sys;sys.path.insert(0,'integrations/web-panel');import role_signal,role_execution;assert role_execution.TTL_MS==120000"],cwd=out,timeout=30,capture_output=True,text=True)
        self.assertEqual(probe.returncode,0,probe.stderr)
        builder=ROOT/'scripts/build-github-release.py'
        if not builder.is_file():
            # Maintainer-only packager is not part of portable installations.
            return
        snap=module('role_snapshot',builder); target=self.root/'snapshot'
        snap.step_web_panel(target)  # safe copy function only: no git or network
        for f in ('role_execution.py','role_signal.py','signal_io.py','backup_run.py','specialists.py','role-state.ts'):
            self.assertTrue((target/'integrations/web-panel'/f).is_file())
        self.assertFalse((out/'storage').exists());self.assertFalse((target/'storage').exists())


    def test_malformed_reserved_namespace_and_clean_legacy(self):
        handle=self.start(); folder=self.root/'storage/role-signals'
        (folder/'execution-malformed.json').write_text('{}',encoding='utf-8')
        rows,status=self.read(); self.assertEqual(status,'partial');self.assertEqual(len(rows['analyst']),1)
        with self.assertRaises(ValueError):self.start(task='T-0101')
        (folder/'execution-malformed.json').unlink();self.assertEqual(self.read()[1],'ok')
        self.assertTrue(re.event_path(self.root,handle).exists())

    def test_lock_collision_then_explicit_fresh_observation(self):
        one=self.start();folder=self.root/'storage/role-signals'
        with re.exclusive(folder/'execution-index.lock'):
            with self.assertRaises(FileExistsError):self.start(task='T-0101')
        self.assertEqual(len(self.read()[0]['analyst']),1)
        self.now+=1000;two=self.start(task='T-0101')
        self.assertNotEqual(one,two);self.assertEqual(len(self.read()[0]['analyst']),2)
        with re.exclusive(re.event_path(self.root,one).with_suffix('.lock')):
            self.now+=1000
            with self.assertRaises(FileExistsError):self.emit('heartbeat',execution=one)
        self.now+=1000; self.emit('heartbeat',execution=one)


    def test_disappearance_mid_scan_is_not_initial_absence(self):
        one=self.start(); folder=self.root/'storage/role-signals'; original=re.checked; calls=0
        def disappearing(path,directory=False):
            nonlocal calls
            if path==folder:
                calls+=1
                if calls==2:raise FileNotFoundError('mid-scan fixture')
            return original(path,directory)
        with patch.object(re,'checked',side_effect=disappearing):self.assertEqual(self.read()[1],'unavailable')
        self.assertTrue(re.event_path(self.root,one).exists())

    def test_occupied_name_rejected_even_if_exists_is_false(self):
        one=self.start(); p=re.event_path(self.root,one); old=p.read_bytes(); original=Path.exists
        def false_exists(path):return False if path==p else original(path)
        with patch.object(re.secrets,'token_hex',return_value=one),patch.object(Path,'exists',false_exists),self.assertRaises(ValueError):self.start(task='T-0101')
        self.assertEqual(p.read_bytes(),old)


    def test_reobserve_same_stale_execution_and_snapshot_identity(self):
        one=self.start(plan='P-0100',client='dot'); initial=self.read()[0]['analyst'][0]
        with self.assertRaises(ValueError):self.emit('reobserve',execution=one)
        self.now+=re.TTL_MS
        self.assertEqual(self.read()[0]['analyst'][0]['freshness'],'stale')
        with self.assertRaises(ValueError):self.emit('heartbeat',execution=one)
        self.assertEqual(self.emit('reobserve',execution=one),one)
        with patch.object(re,'clock',return_value=self.now),patch.object(role_signal.time,'time',return_value=self.now/1000):
            row=next(r for r in role_signal.snapshot(self.root) if r['role']=='analyst')
        self.assertEqual(row['executions_status'],'ok');self.assertEqual(len(row['executions']),1)
        observed=row['executions'][0]
        self.assertEqual(observed['phase'],'heartbeat');self.assertEqual(observed['freshness'],'fresh');self.assertEqual(observed['heartbeat'],self.now)
        for key in ('execution_id','started','role','task_id','plan_id','client'):self.assertEqual(initial[key],observed[key])
        with self.assertRaises(ValueError):self.emit('reobserve',execution=one)
        self.now+=1000;self.emit('heartbeat',execution=one);self.emit('done',execution=one)
        self.now+=re.TTL_MS
        with self.assertRaises(ValueError):self.emit('reobserve',execution=one)

    def test_reobserve_requires_fresh_evidence_and_unchanged_links(self):
        one=self.start(plan='P-0100',client='dot');self.now+=re.TTL_MS;old=re.event_path(self.root,one).read_bytes()
        for evidence,at in [('callback',self.now),('observed-running',self.now-30001),('observed-running',self.now+1)]:
            with patch.object(re,'clock',return_value=self.now),self.assertRaises(ValueError):re.attest(self.root,'reobserve',execution=one,evidence=evidence,observed_at=at)
        for override in ({'task':'T-0101'},{'role':'model-watch'},{'client':'codex'},{'plan':'P-0100'}):
            with self.assertRaises(ValueError):self.emit('reobserve',execution=one,**override)
        duplicate=self.root/'tasks/T-0100-duplicate.md';duplicate.write_text('---\nid: T-0100\n---\n',encoding='utf-8')
        with self.assertRaises(ValueError):self.emit('reobserve',execution=one)
        duplicate.unlink();plan=self.root/'plans/P-0100-fixture.md';original=plan.read_bytes();plan.write_text('---\nid: P-0100\ntasks: T-0101\n---\n',encoding='utf-8')
        with self.assertRaises(ValueError):self.emit('reobserve',execution=one)
        self.assertEqual(re.event_path(self.root,one).read_bytes(),old)
        plan.write_bytes(original);self.emit('reobserve',execution=one)

    def test_request_index_scans_only_twice_per_folder_and_reads_plan_once(self):
        for n in range(200, 637):
            (self.root/'tasks'/f'T-{n:04}-fixture.md').write_text(
                f'---\nid: T-{n:04}\nstatus: RUNNING\n---\n',encoding='utf-8')
        plan=self.root/'plans/P-0100-fixture.md'
        plan.write_text('---\nid: P-0100\ntasks: '+', '.join(f'T-{n:04}' for n in range(200,243))+'\n---\n',encoding='utf-8')
        # 439 cards, 43 distinct links, one plan; write synthetic evidence only.
        folder=self.root/'storage/role-signals';folder.mkdir()
        for n in range(200,243):
            execution=f'{n:032x}'
            payload=dict(source=re.SOURCE,role='analyst',execution=execution,phase='start',
                         started=self.now,heartbeat=self.now,task_id=f'T-{n:04}',plan_id='P-0100',
                         client='codex',evidence='observed-running')
            re.event_path(self.root,execution).write_text(json.dumps(payload),encoding='utf-8')
        counts={'tasks':0,'plans':0};reads={'tasks':0,'plans':0}
        scandir, indexed_read=re.os.scandir,re._read_indexed_card
        def scan(path):
            if Path(path).parent==self.root and Path(path).name in counts:
                counts[Path(path).name]+=1
            return scandir(path)
        def read(path,*args,**kwargs):
            if Path(path).parent.parent==self.root and Path(path).parent.name in reads:
                reads[Path(path).parent.name]+=1
            return indexed_read(path,*args,**kwargs)
        with patch.object(re.os,'scandir',side_effect=scan),patch.object(re,'_read_indexed_card',side_effect=read):
            rows,status=self.read()
        self.assertEqual(status,'ok');self.assertEqual(len(rows['analyst']),43)
        self.assertEqual(counts,{'tasks':2,'plans':2})
        self.assertEqual(reads,{'tasks':43,'plans':1})
        self.assertTrue(all(row['reported_active'] for row in rows['analyst']))

    def test_hardlinked_card_withholds_only_its_link(self):
        self.start();self.start(task='T-0101')
        card=self.root/'tasks/T-0100-fixture.md'
        try:os.link(card,self.root/'tasks/unrelated-copy.md')
        except OSError:self.skipTest('hard links unavailable')
        rows,status=self.read()
        self.assertEqual(status,'partial')
        self.assertEqual([r['task_id'] for r in rows['analyst']],['T-0101'])

    def test_invalid_shared_plan_read_once(self):
        self.start(plan='P-0100');self.start(task='T-0101',plan='P-0100')
        (self.root/'plans/P-0100-fixture.md').write_text('malformed',encoding='utf-8')
        calls=0; original=re._read_indexed_card
        def indexed(path,*args,**kwargs):
            nonlocal calls
            if path.parent.name=='plans':calls+=1
            return original(path,*args,**kwargs)
        with patch.object(re,'_read_indexed_card',side_effect=indexed):
            rows,status=self.read()
        self.assertEqual(status,'partial');self.assertEqual(rows['analyst'],[]);self.assertEqual(calls,1)

    def test_mutation_after_successful_read_invalidates_request(self):
        self.start(); original=re.CardIndex.verify
        def changed(index):
            card=self.root/'tasks/T-0100-fixture.md'
            card.write_text('---\nid: T-9999\n---\n',encoding='utf-8')
            return original(index)
        with patch.object(re.CardIndex,'verify',changed):
            rows,status=self.read()
        self.assertEqual(status,'unavailable');self.assertFalse(any(rows.values()))

    def test_duplicate_appearing_at_final_rescan_invalidates_request(self):
        self.start(); original=re.CardIndex.verify
        def changed(index):
            folder=self.root/'tasks'; stamp=folder.stat()
            (folder/'t-0100-DUP.md').write_text('---\nid: T-0100\n---\n',encoding='utf-8')
            # Coarse/unchanged directory timestamp must not hide a new duplicate.
            os.utime(folder,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
            return original(index)
        with patch.object(re.CardIndex,'verify',changed):
            rows,status=self.read()
        self.assertEqual(status,'unavailable');self.assertFalse(any(rows.values()))

    def test_dot_index_validates_fresh_link_after_final_mutation(self):
        with patch.object(re,'clock',return_value=self.now):
            re.attest_dot(self.root,'start',task='T-0100')
        original=re.CardIndex.verify
        def changed(index):
            (self.root/'tasks/T-0100-fixture.md').unlink()
            return original(index)
        with patch.object(re.CardIndex,'verify',changed):
            rows,status=re.read_dot_attempts(self.root,self.now)
        self.assertEqual((rows,status),([], 'unavailable'))

if __name__=='__main__':unittest.main()
