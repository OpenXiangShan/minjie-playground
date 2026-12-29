"""Exercise the real CLI against disposable ledgers under ~/.tmp."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'scripts' / 'cli.py'


class LedgerTests(unittest.TestCase):
    def setUp(self):
        scratch = Path.home() / '.tmp'
        scratch.mkdir(exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=scratch)))
        self.home = self.root / 'ledger'
        self.db = self.home / 'test #1.sqlite3'
        self.env = dict(os.environ, PERF_EXPLORE_HOME=str(self.home), PERF_EXPLORE_DB=str(self.db))

    def cli(self, *args, code=0):
        proc = subprocess.run([sys.executable, CLI, *args], cwd=self.root, env=self.env,
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, code, proc.stderr)
        self.stderr = proc.stderr
        return json.loads(proc.stderr if code else proc.stdout)

    def start(self, *args):
        return self.cli('start', '--id', 'run1', '--title', 'Research title', '--goal', 'test', *args)

    def test_missing_ledger_is_never_created_by_readers(self):
        for args in [('stats',), ('list', 'runs'), ('query', 'x'), ('show', 'runs', 'run1')]:
            self.assertIn('Ledger not found', self.cli(*args, code=2)['error'])
            self.assertFalse(self.home.exists())

    def test_read_only_mount_and_existing_writer_lock(self):
        self.assertEqual(self.cli('init')['journal_mode'], 'delete')
        self.start()
        lock = Path(str(self.db) + '.lock')
        self.assertFalse(lock.exists())
        self.db.chmod(0o440)
        self.home.chmod(0o550)
        try:
            self.assertEqual(self.cli('stats')['counts']['runs'], 1)
            self.assertEqual(self.cli('list', 'runs')[0], self.cli('show', 'runs', 'run1'))
            self.assertEqual(self.cli('query', 'title')['runs'][0]['id'], 'run1')
            self.assertEqual(self.db.stat().st_mode & 0o777, 0o440)
            self.assertEqual(list(self.home.glob('*.lock')), [])
        finally:
            self.home.chmod(0o770)
        lock.mkdir()
        owner = lock / 'owner.json'
        owner.write_text('{}')
        self.assertEqual(self.cli('stats')['integrity'], 'ok')
        self.assertEqual(owner.read_text(), '{}')

    def test_duplicate_paths_preserve_legacy_metadata(self):
        a, b = self.root/'a.pdf', self.root/'b.pdf'
        a.write_bytes(b'%PDF-1.4\ntest\n')
        b.write_bytes(a.read_bytes())
        first = self.cli('paper', '--title', 'P', '--path', a)
        old = json.loads(first['metadata_json'])
        old.pop('source_paths')
        self.cli('update', 'paper', first['id'], '--data', json.dumps({'metadata': old}))
        for _ in range(2):
            row = self.cli('paper', '--title', 'P', '--path', b, '--data', '{"metadata":{"venue":"ISCA"}}')
        data = json.loads(row['metadata_json'])
        self.assertEqual(first['id'], row['id'])
        self.assertEqual(data['venue'], 'ISCA')
        self.assertEqual(data['source_path'], str(b))
        self.assertEqual(data['source_paths'], [str(a), str(b)])
        self.assertEqual(self.cli('stats')['counts']['papers'], 1)

    def test_resume_and_short_keyword_search(self):
        self.cli('paper', '--id', 'p1', '--title', 'P')
        task = Path(self.start('--paper-id', 'p1', '--bottleneck', 'a long phrase')['task'])
        content = task.read_text()
        self.assertIn('ledger show runs run1\nledger show papers p1', content)
        self.assertNotIn("ledger query 'a long phrase'", content)
        self.assertIn(str(self.db), content)
        self.assertIn((CLI.parents[1] / 'references/report-example.md').as_uri(), content)
        self.cli('update', 'run', 'run1', '--data', '{"bottleneck":"FDIP"}')
        self.assertFalse(any(self.cli('query', 'a long phrase').values()))
        self.assertIn('short keywords', self.stderr)
        self.assertEqual(self.cli('query', 'FDIP')['runs'][0]['id'], 'run1')
        self.assertEqual(self.cli('show', 'runs', 'run1')['paper_id'], 'p1')
        self.start()
        self.assertEqual(task.read_text(), content)

    def test_update_fields_and_metrics_round_trip(self):
        self.start('--data', '{"metrics":{"seed":1}}')
        self.cli('iterate', '--id', 'v1', '--run', 'run1', '--variant', 'ON',
                 '--hypothesis', 'fewer stalls', '--expect', 'lower CPI')
        before = self.cli('stats')['revision']
        for kind, key, bad, good in [('run', 'run1', 'evidence', 'provenance'),
                                     ('iteration', 'v1', 'provenance', 'evidence'),
                                     ('run', 'run1', 'created_at', 'provenance')]:
            error = self.cli('update', kind, key, '--data', json.dumps({bad: {}}), code=2)['error']
            self.assertIn(good, error)
            self.assertIn(bad, error)
        self.assertEqual(self.cli('stats')['revision'], before)
        metrics = json.loads(self.cli('show', 'runs', 'run1')['metrics_json'])
        metrics['scope'] = 'debug'
        patch = self.root / 'patch.json'
        patch.write_text(json.dumps({'metrics': metrics, 'provenance': {'source': 'test'}}))
        row = self.cli('update', 'run', 'run1', '--data', '@' + str(patch))
        self.assertEqual(json.loads(row['metrics_json']), {'scope': 'debug', 'seed': 1})
        self.cli('update', 'iteration', 'v1', '--data', '{"evidence":{"ci_run":null}}')
        row = self.cli('list', 'iterations', '--run', 'run1')[0]
        self.assertEqual(json.loads(row['evidence_json']), {'ci_run': None})

    def test_query_includes_indexed_archive_with_original(self):
        self.start()
        path = str(self.root / 'old.md')
        self.cli('update', 'run', 'run1', '--data', json.dumps({'log_path': path}))
        index = self.home / 'references/board-test/sources.tsv'
        index.parent.mkdir(parents=True)
        archive = index.parent / 'old.md'
        index.write_text(f'{archive}\thost\t{path}\t0\tdigest\n' * 2)
        row = self.cli('query', 'old.md')['runs'][0]
        self.assertEqual(row['log_path'], path)
        self.assertEqual(row['archive_paths'], [str(archive)])
        self.assertNotIn('archive_paths', self.cli('show', 'runs', 'run1'))
