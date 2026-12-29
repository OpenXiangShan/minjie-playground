"""Adapter contracts: reuse existing graph pipeline; never invent loop decisions."""
from pathlib import Path
import json, subprocess, sys, tempfile, unittest
from unittest.mock import patch
import scfg_dcfg_adapter as adapter

class AdapterTests(unittest.TestCase):
    def fixture(self, root):
        pipeline=root/'pipeline';pipeline.mkdir();(pipeline/'lp_pipeline').mkdir()
        (pipeline/'lp_pipeline/cli.py').write_text('# existing CLI\n')
        entry=pipeline/'looppoint.py'
        entry.write_text('''import argparse,json\nfrom pathlib import Path\np=argparse.ArgumentParser()\np.add_argument('--root',type=Path);p.add_argument('--workload');p.add_argument('--through');p.add_argument('--loop-method');p.add_argument('--resume',action='store_true')\na,rest=p.parse_known_args()\nif not a.resume:a.root.mkdir()\n(a.root/'discovery').mkdir(exist_ok=True);(a.root/'validation').mkdir(exist_ok=True)\n(a.root/'discovery/loops.json').write_text(json.dumps({'method':a.loop_method,'loops':[{'loop_id':'existing-loop'}]}))\n(a.root/'validation/loop-classification.json').write_text(json.dumps({'unchanged':'upstream decision'}))\n(a.root/'maps-stage.json').write_text(json.dumps({'method':a.loop_method,'loops':1}))\ns={'maps':'MAPS_GENERATED','regions':'REGIONS_CLUSTERED','checkpoints':'CHECKPOINTS_RESTORED_REPLAYED','performance':'QEMU_STAGES_FINISHED'}[a.through]\n(a.root/'result.json').write_text(json.dumps({'status':s}))\n''')
        qemu=root/'qemu';qemu.write_bytes(b'unchanged-qemu');qemu.chmod(0o755)
        source=root/'source';source.mkdir();image=root/'image.json';image.write_text('{}')
        return dict(pipeline_source=pipeline, root=root/'run', workload='fft', qemu=qemu,source=source,image=image)

    def test_dcfg_default_explicit_multi_and_no_old_filters(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));cmd=adapter.build_command(**opts)
            self.assertEqual(cmd[cmd.index('--loop-method')+1],'dcfg');self.assertEqual(cmd[cmd.index('--tcg')+1],'multi')
            self.assertEqual(cmd[cmd.index('--through')+1],'maps')
            self.assertNotIn('select_stable_worker_loops',' '.join(cmd));self.assertNotIn('--exclude-work-pcs',cmd)

    def test_scfg_is_passed_to_same_entry(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));cmd=adapter.build_command(**opts,loop_method='scfg');self.assertEqual(cmd[cmd.index('--loop-method')+1],'scfg')

    def test_missing_qemu_or_pipeline_fails_before_execution(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));opts['qemu'].unlink()
            with self.assertRaises(ValueError):adapter.build_command(**opts)
            self.assertFalse(opts['root'].exists())

    def test_restore_stage_requires_restorer(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t))
            with self.assertRaises(ValueError):adapter.build_command(**opts,through='checkpoints')

    def test_new_run_requires_source_and_image(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));opts.pop('source')
            with self.assertRaises(ValueError):adapter.build_command(**opts)

    def test_no_preexisting_output_overwrite(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));opts['root'].mkdir();sentinel=opts['root']/'keep';sentinel.write_text('keep')
            with self.assertRaises(ValueError):adapter.run(**opts)
            self.assertEqual(sentinel.read_text(),'keep')

    def test_real_subprocess_adapter_keeps_upstream_loop_decisions(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));r=adapter.run(**opts)
            self.assertEqual(r['status'],'MAPS_GENERATED');self.assertEqual(r['algorithm_owner'],'external SCFG/DCFG pipeline')
            loops=json.loads((opts['root']/'discovery/loops.json').read_text());self.assertEqual(loops['loops'],[{'loop_id':'existing-loop'}])
            cls=json.loads((opts['root']/'validation/loop-classification.json').read_text());self.assertEqual(cls,{'unchanged':'upstream decision'})
            self.assertFalse((opts['root']/'stable-loop-markers.txt').exists())

    def test_resume_preserves_method_tcg_and_implementation(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));adapter.run(**opts)
            with self.assertRaises(ValueError):adapter.run(**opts,resume=True,loop_method='scfg')
            (opts['pipeline_source']/'looppoint.py').write_text('# changed')
            with self.assertRaises(ValueError):adapter.run(**opts,resume=True)

    def test_resume_to_regions_passes_review_without_writing_it(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));adapter.run(**opts);review=Path(t)/'review.json';review.write_text('{"external":"review"}')
            result=adapter.run(**opts,resume=True,through='regions',review=review)
            self.assertEqual(result['status'],'REGIONS_CLUSTERED');self.assertEqual(review.read_text(),'{"external":"review"}')

    def test_missing_review_blocked_result_not_pass(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));adapter.run(**opts)
            r=adapter.check_result(opts['root'],{'status':'BLOCKED_READ_ONLY_REVIEW'},'regions')
            self.assertEqual(r['status'],'BLOCKED_READ_ONLY_REVIEW');self.assertFalse(r['stage_complete'])

    def test_no_silent_success_when_result_missing(self):
        with tempfile.TemporaryDirectory()as t:
            root=Path(t)
            with self.assertRaises(ValueError):adapter.check_result(root,None,'maps')

    def test_main_generator_routes_without_legacy_input_or_nemu(self):
        import generate_checkpoint as g
        with patch.object(adapter,'main',return_value=0)as call, patch.object(g,'validate_input_args',side_effect=AssertionError('legacy validation must not run')):
            with patch.object(sys,'argv',['generate_checkpoint.py','--sampling-method','looppoint','--root','somewhere']):self.assertEqual(g.main(),0)
            self.assertEqual(call.call_args.args[0],['--root','somewhere'])

    def test_qemu_change_blocks_resume(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));adapter.run(**opts);opts['qemu'].write_bytes(b'different-qemu')
            with self.assertRaises(ValueError):adapter.run(**opts,resume=True)

    def test_no_restore_or_rule_drift_on_resume(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));rules=Path(t)/'rules.json';rules.write_text('{}')
            adapter.run(**opts,rules=rules);rules.write_text('{"changed":true}')
            with self.assertRaises(ValueError):adapter.run(**opts,resume=True,rules=rules)

    def test_input_manifest_drift_rejected(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));adapter.run(**opts);opts['image'].write_text('{"firmware":"changed"}')
            with self.assertRaises(ValueError):adapter.run(**opts,resume=True)

    def test_upstream_nonzero_is_not_a_result_success(self):
        with tempfile.TemporaryDirectory()as t:
            opts=self.fixture(Path(t));(opts['pipeline_source']/'looppoint.py').write_text('raise SystemExit(9)')
            with self.assertRaises(RuntimeError):adapter.run(**opts)
            result=json.loads(opts['root'].with_name('run.minjie').joinpath('result.json').read_text())
            self.assertEqual(result['returncode'],9);self.assertFalse(result['stage_complete'])

    def test_performance_blocked_is_not_completed(self):
        with tempfile.TemporaryDirectory()as t:
            root=Path(t);p=root/'roi-performance/fft';p.mkdir(parents=True)
            (p/'comparison.json').write_text('{"status":"BLOCKED_TARGET_BACKEND"}')
            r=adapter.check_result(root,{'workload':'fft','status':'QEMU_STAGES_FINISHED'},'performance')
            self.assertFalse(r['stage_complete'])

    def test_no_schema_less_performance_success(self):
        with tempfile.TemporaryDirectory()as t:
            root=Path(t);p=root/'roi-performance/fft';p.mkdir(parents=True)
            (p/'comparison.json').write_text('{"status":"UNKNOWN"}')
            with self.assertRaises(ValueError):adapter.check_result(root,{'workload':'fft','status':'QEMU_STAGES_FINISHED'},'performance')

if __name__=='__main__':unittest.main(verbosity=2)
