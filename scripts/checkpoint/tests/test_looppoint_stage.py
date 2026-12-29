import tempfile
import unittest
from pathlib import Path

from step_looppoint import (build_profile_command, build_checkpoint_command,
                            validate_marker_snapshot)
from step_cluster import build_cluster_command, max_k_for_workload

class LoopPointCommandTests(unittest.TestCase):
    def test_profile_command_requires_dual_hart_and_explicit_ranges(self):
        with tempfile.TemporaryDirectory() as td:
            plugin=Path(td)/'profilingv2.so';plugin.write_bytes(b'x')
            cmd=build_profile_command(qemu_bin='qemu',plugin=str(plugin),
                workload_bin='image.bin',workload='demo',target_dir='profile',
                interval=100, copies=2,qemu_memory='8G',app_range='0x1000:0x2000',
                marker_range='0x1100:0x1200',excludes=['0x1180:0x1190'])
            self.assertIn('-smp',cmd); self.assertEqual(cmd[cmd.index('-smp')+1],'2')
            plugin_arg=cmd[cmd.index('-plugin')+1]
            self.assertIn('app-begin=0x1000',plugin_arg)
            self.assertIn('exclude=0x1180:0x1190',plugin_arg)
            markers = Path(td) / 'selected-loops.txt'
            markers.write_text('0x108\n')
            selected = build_profile_command(qemu_bin='qemu', plugin=str(plugin),
                workload_bin='image.bin', workload='demo', target_dir='profile',
                interval=100, copies=2, qemu_memory='8G', app_range='0x1000:0x2000',
                marker_range='0x1100:0x1200', excludes=['0x1180:0x1190'],
                loop_marker_file=markers)
            self.assertIn(f'loop-markers={markers}',
                          selected[selected.index('-plugin') + 1])
            with self.assertRaises(ValueError):
                build_profile_command(qemu_bin='qemu',plugin=str(plugin),
                    workload_bin='image.bin',workload='demo',target_dir='profile',
                    interval=100,copies=1,qemu_memory='8G',app_range='0x1000:0x2000',
                    marker_range='0x1100:0x1200')
            auto_filtered = build_profile_command(qemu_bin='qemu',plugin=str(plugin),
                workload_bin='image.bin',workload='demo',target_dir='profile',
                interval=100,copies=2,qemu_memory='8G',app_range='0x1000:0x2000',
                marker_range='0x1100:0x1200')
            self.assertIn('-plugin', auto_filtered)
            loop_markers = Path(td) / 'loop-markers.txt'
            loop_markers.write_text('0x1000\n')
            excluded_pcs = Path(td) / 'excluded-work-pcs.txt'
            excluded_pcs.write_text('0x1010\n')
            selected = build_profile_command(qemu_bin='qemu', plugin=str(plugin),
                workload_bin='image.bin', workload='demo', target_dir='profile',
                interval=100, copies=2, qemu_memory='8G', app_range='0x1000:0x2000',
                marker_range='0x1100:0x1200', excludes=['0x1180:0x1190'],
                loop_marker_file=loop_markers,
                excluded_work_pcs_file=excluded_pcs)
            plugin_arg = selected[selected.index('-plugin') + 1]
            self.assertIn(f'loop-markers={loop_markers}', plugin_arg)
            self.assertIn(f'exclude-work-pcs={excluded_pcs}', plugin_arg)

    def test_checkpoint_command_uses_loop_marker_mode(self):
        with tempfile.TemporaryDirectory() as td:
            targets=Path(td)/'targets.tsv';targets.write_text('0\t0x1000\t1\n')
            cmd=build_checkpoint_command(qemu_bin='qemu',workload_bin='image.bin',
                workload='demo',archive_root='archive',target_file=str(targets),
                copies=2,qemu_memory='8G')
            machine=cmd[cmd.index('-M')+1]
            self.assertIn('checkpoint-mode=LoopPointCheckpoint',machine)
            self.assertIn(f'looppoint-targets={targets}',machine)

    def test_looppoint_cluster_seed_can_be_fixed(self):
        cmd=build_cluster_command(simpoint_bin='simpoint', archive_root='a',
            workload='w', cpu_bind='0', mem_bind='0', max_k=30,
            seedkm=123456, seedproj=654321)
        self.assertEqual(cmd[cmd.index('-seedkm')+1], '123456')
        self.assertEqual(cmd[cmd.index('-seedproj')+1], '654321')

    def test_looppoint_cluster_uses_paper_projection_and_max_k(self):
        cmd=build_cluster_command(simpoint_bin='simpoint', archive_root='a',
            workload='xalancbmk', cpu_bind='0', mem_bind='0', max_k=50,
            seedkm=1, seedproj=2, projection_dim=100, exact_max_k=True)
        self.assertEqual(cmd[cmd.index('-maxK')+1], '50')
        self.assertEqual(cmd[cmd.index('-dim')+1], '100')
        self.assertEqual(max_k_for_workload('xalancbmk', 50), 100)

if __name__=='__main__': unittest.main()

class LoopPointPipelineTests(unittest.TestCase):
    def test_looppoint_rejects_non_paper_max_k_override(self):
        import step_looppoint as stage
        with self.assertRaisesRegex(ValueError, "fixes SimPoint maxK at 50"):
            stage.run_legacy_looppoint_pipeline(
                archive_root='unused', workload='demo', workload_bin='demo.bin',
                interval=10, copies=2, qemu_memory='64M', max_k=60,
                app_range='0x1000:0x2000', marker_range='0x1000:0x1100')

    def test_profile_requires_guest_success_trap(self):
        from step_looppoint import validate_guest_completion
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / 'profile.out'
            log.write_text('Hit BAD TRAP\n')
            with self.assertRaisesRegex(ValueError, 'HIT GOOD TRAP'):
                validate_guest_completion(log)
            log.write_text('Hit GOOD TRAP\n')
            validate_guest_completion(log)

    def test_marker_snapshot_must_match_global_pc_count(self):
        import json
        with tempfile.TemporaryDirectory() as td:
            sidecar = Path(td) / 'slice.markers.json'
            sidecar.write_text(json.dumps({"pc_counts": {"0x11666": 29411}}))
            marker = {"hart": 1, "pc": "0x11666", "count": "29412"}
            validate_marker_snapshot(sidecar, marker)
            sidecar.write_text(json.dumps({"pc_counts": {"0x11666": 45909}}))
            with self.assertRaisesRegex(ValueError, "expected count 29411.*45909"):
                validate_marker_snapshot(sidecar, marker)
            sidecar.write_text(json.dumps({"pc_counts": {"0x11666": 29412}}))
            taken_marker = {"pc": "0x11666", "count": "29412",
                            "kind": "taken"}
            validate_marker_snapshot(sidecar, taken_marker)
            sidecar.write_text(json.dumps({"pc_counts": {"0x11666": 29411}}))
            with self.assertRaisesRegex(ValueError, "expected count 29412"):
                validate_marker_snapshot(sidecar, taken_marker)

    def test_profile_is_converted_before_cluster_and_report_has_metadata(self):
        import gzip
        import json
        from types import SimpleNamespace
        from unittest.mock import patch
        import step_looppoint as stage
        from generate_checkpoint import profiling_dir, checkpoint_stage_name

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plugin = root / 'plugin.so'
            plugin.write_bytes(b'fixture')
            row = {'type': 'region', 'index': 0,
                   'start': {'hart': 0, 'pc': '0x1000', 'count': '1'},
                   'end': {'hart': 1, 'pc': '0x1004', 'count': '2'},
                   'work': [2, 3], 'bbv': {'hart0:0x1004': 2,
                                          'hart1:0x1004': 3}}
            calls = []

            def run(command, out_log, err_log):
                calls.append(command)
                Path(out_log).parent.mkdir(parents=True, exist_ok=True)
                Path(out_log).write_text('Hit GOOD TRAP\n')
                Path(err_log).write_text('')
                if '-plugin' in command:
                    plugin_arg = command[command.index('-plugin') + 1]
                    target = next(x.split('=', 1)[1] for x in plugin_arg.split(',')
                                  if x.startswith('target='))
                    profile = Path(target)
                    profile.mkdir(parents=True, exist_ok=True)
                    (profile / 'looppoint-regions.jsonl').write_text(
                        json.dumps(row) + '\n' +
                        json.dumps({'type': 'complete', 'regions': 1,
                                    'work': 5, 'raw_work': 5}) + '\n')
                    events = []
                    for i in range(10):
                        events.append({'hart': 0, 'header_pc': '0x1000',
                                       'branch_pc': '0x1004',
                                       'branch_count': i + 1,
                                       'iteration_work': 100,
                                       'has_load': True, 'has_compute': True,
                                       'has_side_effect': False})
                    (profile / 'looppoint-loops.jsonl').write_text(
                        ''.join(json.dumps(event) + '\n' for event in events))
                    (profile / 'looppoint-loop-bodies.jsonl').write_text('')
                else:
                    checkpoint = root / checkpoint_stage_name() / 'lock' / '0'
                    checkpoint.mkdir(parents=True, exist_ok=True)
                    (checkpoint / '_0_1.zstd').write_bytes(b'checkpoint')
                    (checkpoint / '_0_1.zstd.markers.json').write_text(
                        '{"pc_counts":{"0x1000":0}}\n')
                return 0

            def middle(**kwargs):
                from looppoint_metadata import (validate_complete_profile,
                                                 write_simpoint_bbv, write_metadata)
                profile = Path(kwargs['profile_path'])
                output = Path(kwargs['output_dir'])
                output.mkdir(parents=True)
                rows = validate_complete_profile(profile)
                self.assertEqual(rows[0]['bbv'], row['bbv'])
                bbv = output / 'simpoint_bbv.gz'
                write_simpoint_bbv(rows, bbv)
                with gzip.open(bbv, 'rt') as handle:
                    self.assertIn(':1:2 :2:3', handle.read())
                (output / 'simpoints0').write_text('0 0\n')
                (output / 'weights0').write_text('1 0\n')
                (output / 'labels0').write_text('0 0\n')
                return write_metadata(profile, output / 'simpoints0', output / 'weights0',
                                      output / 'looppoint.json', output / 'looppoint.targets.tsv')

            with patch.object(stage, 'load_qemu_paths', return_value=SimpleNamespace(
                    qemu='qemu', looppoint_plugin=str(plugin))), \
                    patch.object(stage, 'resolve_qemu_memory', return_value='64M'), \
                    patch.object(stage, 'run_logged', side_effect=run), \
                    patch.object(stage, 'run_middle_stage', side_effect=middle):
                metadata = stage.run_legacy_looppoint_pipeline(
                    archive_root=td, workload='lock', workload_bin='lock.bin',
                    interval=10, copies=2, qemu_memory='64M', max_k=50,
                    app_range='0x1000:0x2000', marker_range='0x1000:0x1100',
                    excludes=['0x1080:0x1090'], simpoint_bin='simpoint')
            self.assertEqual(metadata['0']['simulation']['start']['source_hart'], 0)
            report = json.loads((root / checkpoint_stage_name() / 'lock' /
                                 'looppoint-profile-report.json').read_text())
            self.assertEqual(report['per_hart_work'], [2, 3])
            self.assertEqual(len(calls), 3)
            self.assertIn('loop-markers=', calls[1][calls[1].index('-plugin') + 1])
