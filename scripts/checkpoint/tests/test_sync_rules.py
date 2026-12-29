from pathlib import Path
import json
import tempfile
import unittest
import scfg_dcfg_adapter as adapter
import test_scfg_dcfg_adapter as fixtures

class SyncOptions(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.options=fixtures.AdapterTests().fixture(Path(tmp.name))
        self.rules=Path(tmp.name)/'custom.json';self.rules.write_text('{}')

    def test_omitted_means_no_rules_or_implicit_dependency(self):
        default=self.options['pipeline_source']/'map_rules.json'
        default.write_text('bad catalog should never be read')
        command=adapter.build_command(**self.options)
        for flag in ('--rules','--sync-rules','--sync-rules-mode'):
            self.assertNotIn(flag,command)
        adapter.run(**self.options)
        default.unlink()
        adapter.run(**self.options,resume=True)
        state=self.options['root'].with_name('run.minjie')
        self.assertEqual(json.loads((state/'binding.json').read_text())['sync_rules_mode'],'none')
        self.assertNotIn('sync_rules',json.loads((state/'dependencies.json').read_text()))
        with self.assertRaises(ValueError):adapter.run(**self.options,resume=True,sync_rules=self.rules)

    def test_explicit_catalog_only(self):
        for args in [dict(sync_rules=self.rules),dict(rules=self.rules),dict(sync_rules=self.rules,sync_rules_mode='replace')]:
            command=adapter.build_command(**self.options,**args)
            self.assertEqual(command[command.index('--sync-rules')+1],str(self.rules))
            self.assertNotIn('extend',command)

    def test_invalid_options(self):
        for args in [dict(sync_rules_mode='replace'),dict(sync_rules_mode='extend',sync_rules=self.rules),
                     dict(sync_rules=self.rules,rules=self.rules),dict(sync_rules_mode='default')]:
            with self.assertRaises(ValueError):adapter.build_command(**self.options,**args)

    def test_resume_does_not_autofill_previous_catalog(self):
        adapter.run(**self.options,sync_rules=self.rules)
        with self.assertRaises(ValueError):adapter.run(**self.options,resume=True)
        adapter.run(**self.options,resume=True,sync_rules=self.rules)
        self.rules.write_text('{"modified":true}')
        with self.assertRaises(ValueError):adapter.run(**self.options,resume=True,sync_rules=self.rules)
