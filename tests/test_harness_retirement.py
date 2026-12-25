import json, tempfile, unittest, sys
from pathlib import Path
HUB=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(HUB/'tools'))
import harness_profile as hp

class RetiredPanel(unittest.TestCase):
    def test_merge_retired_only_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            live=Path(tmp)/'package.json'; ref=Path(tmp)/'reference.json'
            keep='@local/dsh-personal'
            retired=sorted(hp.RETIRED_PANEL_PACKAGES)
            def data(deps,bundles):
                return {'dependencies':deps,'dsh':{'profile':{'bundles':bundles}},'custom':{'keep':True}}
            old=data({**{x:'link:old' for x in retired}, keep:'link:private'},retired+[keep])
            reference=data({},[])
            live.write_text(json.dumps(old),encoding='utf-8');ref.write_text(json.dumps(reference),encoding='utf-8')
            diff=hp.composition_difference(old,reference)
            self.assertEqual(diff['retired_dependencies'],retired)
            res=hp.merge_profile(live,ref)
            self.assertTrue(res['changed']);self.assertEqual(sorted(res['removed_dependencies']),retired)
            self.assertTrue(Path(res['backup']).exists());self.assertEqual(json.loads(Path(res['backup']).read_text()),old)
            result=json.loads(live.read_text());self.assertEqual(result,data({keep:'link:private'},[keep]))
            self.assertFalse(hp.merge_profile(live,ref)['changed'])
            self.assertFalse(hp.composition_difference(result,reference)['retired_dependencies'])
    def test_retired_reference_cannot_reinstall(self):
        data={'dependencies':{next(iter(hp.RETIRED_PANEL_PACKAGES)):'link:old'}}
        with self.assertRaises(hp.ProfileError):hp.composition_difference({},data)

    def test_verify_flags_retired_lock_and_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);live=d/'package.json';ref=d/'reference.json'
            live.write_text('{}');ref.write_text('{}')
            old=next(iter(hp.RETIRED_PANEL_PACKAGES))
            lock=d/'pnpm-lock.yaml';lock.write_text(old+'\n')
            junction=d/'node_modules'/old;junction.mkdir(parents=True)
            info=hp.verify_profile(live,ref)
            self.assertFalse(info['ok'])
            self.assertEqual(info['retired_lock_entries'],[old])
            self.assertEqual(info['retired_node_modules'],[old])
            lock.write_text('lockfileVersion: 9.0\n');junction.rmdir()
            self.assertTrue(hp.verify_profile(live,ref)['ok'])
