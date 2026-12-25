import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import delegate
from coordination_events import Observation


class CoordinationDelegateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / 'storage').mkdir()
        self.enterContext(patch.object(delegate, 'HUB', self.root))
        self.enterContext(patch.object(delegate, 'ARTIFACTS', self.root / 'artifacts'))
        self.enterContext(patch.object(delegate, 'snapshot_cards', return_value={}))
        self.note = self.enterContext(patch.object(delegate, '_note_card'))
        self.plan = dict(task='T-0400', route='local', worker='codex', model='requested',
                         part_id='part-1', effort='high', prompt='private-canary',
                         command=['private-command'], cwd=str(self.root), timeout=42, note_card=True)
        self.child = MagicMock()
        self.child.__enter__.return_value = self.child
        self.child.returncode = 0
        def spawn(*args, stdout, **kwargs):
            stdout.write('mock child output\n')
            return self.child

        self.spawn = self.enterContext(patch.object(delegate.subprocess, 'Popen', side_effect=spawn))

    def events(self):
        files = list((self.root / 'storage' / 'coordination-events').glob('*.jsonl'))
        self.assertEqual(len(files), 1)
        raw = files[0].read_text(encoding='ascii')
        self.assertNotIn('private', raw)
        return [json.loads(line) for line in raw.splitlines()]

    def test_success_publishes_finish_only_after_receipt(self):
        original = delegate.hubio.write_json_atomic

        def persisted(path, result):
            original(path, result)
            if path.name == 'run.json':
                self.assertEqual([event['kind'] for event in self.events()], ['start'])

        with patch.object(delegate.hubio, 'write_json_atomic', side_effect=persisted):
            result = delegate._execute(self.plan)
        self.child.communicate.assert_called_once_with('private-canary', timeout=42)
        self.child.kill.assert_not_called()
        self.note.assert_called_once()
        self.assertTrue(result['ok'])
        start, finish = self.events()
        self.assertEqual(finish['kind'], 'finish')
        self.assertTrue(finish['receipt_written'])
        self.assertEqual(start['run_id'], result['run_id'])
        self.assertEqual(finish['started_at'], start['started_at'])
        self.assertIsNone(finish['confirmed_model'])
        self.assertEqual(finish['requested_model'], 'requested')

    def test_launch_error_has_no_start(self):
        self.spawn.side_effect = FileNotFoundError('private path')
        result = delegate._execute(self.plan)
        self.assertFalse(result['executed'])
        event, = self.events()
        self.assertEqual(event['kind'], 'launch_error')
        self.assertIsNone(event['started_at'])

    def test_budget_denial_has_no_start(self):
        self.plan['preflight'] = {'budget': {'amount': 1, 'cap': 1}}
        with patch.object(delegate.budget_tool, 'reserve', return_value={'allow': False, 'reason': 'private-canary'}):
            result = delegate._execute(self.plan)
        self.spawn.assert_not_called()
        self.assertFalse(result['executed'])
        event, = self.events()
        self.assertEqual(event['kind'], 'blocked')
        self.assertIsNone(event['started_at'])

    def test_interrupt_has_no_false_finish(self):
        self.child.communicate.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            delegate._execute(self.plan)
        self.child.kill.assert_called_once()
        self.assertEqual([event['kind'] for event in self.events()], ['start'])
        self.assertFalse(list((self.root / 'artifacts').rglob('run.json')))

    def test_timeout_and_observation_failure(self):
        self.child.communicate.side_effect = subprocess.TimeoutExpired('private-command', 42)
        result = delegate._execute(self.plan)
        self.assertFalse(result['ok'])
        self.assertEqual([event['kind'] for event in self.events()], ['start', 'error'])
        self.child.communicate.side_effect = None
        (self.root / 'storage').rename(self.root / 'moved-storage')
        self.assertTrue(delegate._execute(self.plan)['ok'])

    def test_invalid_id_and_heartbeat_interval(self):
        invalid = Observation(self.root, dict(self.plan, task='../private'), 'run')
        invalid.start()
        self.assertFalse((self.root / 'storage' / 'coordination-events').exists())
        observation = Observation(self.root, self.plan, 'run')
        signal = MagicMock()
        signal.wait.side_effect = [False, True]
        observation.stop_signal = signal
        with patch.object(observation, 'emit') as emit:
            observation._heartbeat()
        emit.assert_called_once_with('heartbeat')
        self.assertEqual([call.args for call in signal.wait.call_args_list], [(30,), (30,)])

    def test_existing_run_file_never_appended(self):
        folder = self.root / 'storage' / 'coordination-events'
        folder.mkdir()
        foreign = folder / 'collision.jsonl'
        foreign.write_bytes(b'foreign existing run')
        observation = Observation(self.root, self.plan, 'collision')
        observation.start()
        self.assertIsNone(observation.path)
        observation.emit('heartbeat')
        observation.emit('finish', receipt_written=True, ok=True)
        self.assertEqual(foreign.read_bytes(), b'foreign existing run')
        self.assertIsNone(observation.thread)

    def test_safe_provider_model_id(self):
        observation = Observation(self.root, dict(self.plan, model='deepseek/deepseek-chat'), 'safe')
        observation.start()
        observation.stop()
        event, = self.events()
        self.assertEqual(event['requested_model'], 'deepseek/deepseek-chat')
        self.assertIsNone(event['confirmed_model'])
