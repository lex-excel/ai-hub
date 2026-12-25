import json,os,tempfile,threading,time,unittest
from pathlib import Path
from server import ObservationCache, observation_revision, role_deadline

class Clock:
    def __init__(self): self.t=10
    def mono(self):return self.t
    def wall(self):return 1000+self.t
class CacheTest(unittest.TestCase):
    def test_cached_revision_and_fallback(self):
        c=Clock();rev=[b'a'];calls=[]
        cache=ObservationCache(lambda:rev[0],lambda:calls.append(1) or {'status':'ok','n':len(calls)},lambda v:True,monotonic=c.mono,wall=c.wall,fallback=7.5)
        first=cache.get();self.assertIs(first,cache.get());self.assertEqual(len(calls),1)
        c.t+=3;rev[0]=b'b';self.assertEqual(cache.get()['n'],2)
        c.t+=7.5;self.assertEqual(cache.get()['n'],3)
    def test_change_during_scan_never_reused(self):
        rev=[b'a'];calls=[]
        def read():
            calls.append(1);rev[0]=b'b';return ['actual']
        cache=ObservationCache(lambda:rev[0],read,lambda v:True)
        self.assertEqual(cache.get(),['actual']);self.assertIsNone(cache.value)
        self.assertEqual(cache.get(),['actual']);self.assertEqual(len(calls),2)
    def test_failure_never_serves_old_activity(self):
        rev=[b'a'];fail=[False]
        def read():
            if fail[0]:raise OSError('private path not exposed')
            return ['fresh']
        cache=ObservationCache(lambda:rev[0],read,lambda x:True)
        self.assertEqual(cache.get(),['fresh']);rev[0]=b'b';fail[0]=True
        self.assertIsNone(cache.get());self.assertIsNone(cache.value)
        def bad_revision():raise OSError('metadata unreachable')
        cache.revision=bad_revision;self.assertIsNone(cache.get())
    def test_single_flight_concurrent(self):
        started=threading.Event();release=threading.Event();calls=[];results=[]
        def read():
            calls.append(1);started.set();release.wait(1);return ['same']
        cache=ObservationCache(lambda:b'a',read,lambda x:True,lock_timeout=.8)
        a=threading.Thread(target=lambda:results.append(cache.get()));b=threading.Thread(target=lambda:results.append(cache.get()))
        a.start();self.assertTrue(started.wait(.5));b.start();release.set();a.join();b.join()
        self.assertEqual(len(calls),1);self.assertEqual(results,[['same'],['same']])
    def test_lock_timeout_fail_closed(self):
        cache=ObservationCache(lambda:b'a',lambda:['fresh'],lambda x:True,lock_timeout=.01)
        cache.get();cache.lock.acquire()
        try:self.assertIsNone(cache.get())
        finally:cache.lock.release()
    def test_ttl_boundary(self):
        c=Clock();calls=[]
        stamp=int(c.wall()*1000)-119000
        def read():calls.append(1);return [{'role':'dot-work','phase':'heartbeat','heartbeat':stamp,'dot_attempts':[]}]
        cache=ObservationCache(lambda:b'a',read,lambda x:True,role_deadline,monotonic=c.mono,wall=c.wall)
        cache.get();c.t+=.5;cache.get();self.assertEqual(len(calls),1);c.t+=.5;cache.get();self.assertEqual(len(calls),2)
    def test_filesystem_revision_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'storage'/'role-signals').mkdir(parents=True);(root/'storage'/'coordination-events').mkdir()
            for d in ['tasks','plans','agents','config']:(root/d).mkdir()
            f=root/'storage'/'role-signals'/'dot-work-test.json';f.write_text('a')
            rev=observation_revision(root,'roles');self.assertEqual(rev,observation_revision(root,'roles'))
            f.write_text('longer');self.assertNotEqual(rev,observation_revision(root,'roles'))
            rev=observation_revision(root,'roles');(root/'storage'/'tasks.json').write_text('{}');self.assertNotEqual(rev,observation_revision(root,'roles'))
            c=observation_revision(root,'coordination');(root/'storage'/'coordination-events'/'event.jsonl').write_text('x');self.assertNotEqual(c,observation_revision(root,'coordination'))
            # A deliberately same-size/same-mtime rewrite may not invalidate
            # metadata, but the bounded fallback test above forces fresh read.
            self.assertEqual(len(c),32)
    def test_hardlink_and_same_metadata_identity_invalidate(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);parent=root/'storage'/'role-signals';parent.mkdir(parents=True)
            f=parent/'dot-work-test.json';f.write_text('abc')
            from signal_io import checked
            def read():return ['valid'] if checked(f) else []
            cache=ObservationCache(lambda:observation_revision(root,'roles'),read,lambda v:True)
            rev=observation_revision(root,'roles');self.assertEqual(cache.get(),['valid'])
            alias=root/'outside-parent';os.link(f,alias)
            self.assertNotEqual(rev,observation_revision(root,'roles'))
            self.assertIsNone(cache.get());alias.unlink()
            self.assertEqual(cache.get(),['valid'])
            old=f.stat();rev=observation_revision(root,'roles')
            replacement=root/'replacement';replacement.write_text('xyz')
            os.utime(replacement,ns=(old.st_atime_ns,old.st_mtime_ns))
            parent_stat=parent.stat();os.replace(replacement,f)
            os.utime(parent,ns=(parent_stat.st_atime_ns,parent_stat.st_mtime_ns))
            self.assertEqual(old.st_size,f.stat().st_size)
            self.assertEqual(old.st_mtime_ns,f.stat().st_mtime_ns)
            self.assertNotEqual(old.st_ino,f.stat().st_ino)
            self.assertNotEqual(rev,observation_revision(root,'roles'))
    def test_reparse_directory_metadata_fail_closed(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);parent=root/'storage'/'role-signals';parent.mkdir(parents=True)
            old=Path.lstat
            def fake(path):
                i=old(path)
                if path==parent:return SimpleNamespace(st_mode=i.st_mode,st_ino=i.st_ino,st_file_attributes=1024)
                return i
            from signal_io import checked
            cache=ObservationCache(lambda:observation_revision(root,'roles'),lambda:['valid'] if checked(parent,True) else [],lambda x:True)
            self.assertEqual(cache.get(),['valid'])
            with patch.object(Path,'lstat',fake):
                self.assertIsNone(cache.get());self.assertIsNone(cache.value)
    def test_directory_link_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'storage').mkdir();target=root/'target';target.mkdir()
            try:os.symlink(target,root/'storage'/'role-signals',target_is_directory=True)
            except OSError as e:self.skipTest('ordinary symlink creation unavailable: '+str(e.winerror if hasattr(e,'winerror') else e.errno))
            with self.assertRaises(OSError):observation_revision(root,'roles')
if __name__=='__main__':unittest.main()
