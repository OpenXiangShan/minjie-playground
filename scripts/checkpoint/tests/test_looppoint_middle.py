"""Middle-stage contracts independent of loop discovery and QEMU."""
import gzip
import json
import os
from pathlib import Path
import tempfile
import unittest

from looppoint_metadata import build_looppoint_metadata, write_metadata


def profiles():
    rows = []
    for i, work in enumerate(([5, 5], [30, 60], [10, 10])):
        rows.append({"type": "region", "index": i,
                     "start": {"hart": 0, "pc": "0x100", "count": str(i + 1)},
                     "end": {"hart": 1, "pc": "0x100", "count": str(i + 2)},
                     "work": work, "raw_work": work,
                     "bbv": {"hart0:0x104": work[0], "hart1:0x104": work[1]}})
    return rows


def write_profile(path, rows=None):
    rows = profiles() if rows is None else rows
    total = sum(sum(row["work"]) for row in rows)
    footer = {"type": "complete", "regions": len(rows), "work": total,
              "raw_work": total, "total_work": total,
              "filtered_total_work": total}
    path.write_text("".join(json.dumps(row) + "\n" for row in [*rows, footer]))


def outputs(root):
    (root / 'simpoints0').write_text('0 0\n2 1\n')
    (root / 'weights0').write_text('0.666667 0\n0.333333 1\n')
    (root / 'labels0').write_text('0 0\n0 0.1\n1 0\n')


class MiddleMetadataTests(unittest.TestCase):
    def test_metadata_preserves_cluster_input_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            outputs(root)
            write_profile(root / 'profile.jsonl')
            bbv = root / 'simpoint_bbv.gz'
            bbv.write_bytes(b'archived-clustering-input')
            write_metadata(root / 'profile.jsonl', root / 'simpoints0',
                           root / 'weights0', root / 'looppoint.json', root / 'targets.tsv')
            self.assertEqual(bbv.read_bytes(), b'archived-clustering-input')

    def test_variable_regions_use_cluster_work_not_interval_weight(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            outputs(root)
            result = build_looppoint_metadata(profiles(), root / 'simpoints0', root / 'weights0')
            self.assertEqual(result['0']['cluster_work'], 100)
            self.assertEqual(result['0']['cluster_region_count'], 2)
            self.assertAlmostEqual(result['0']['simpoint_weight'], 2 / 3, places=5)
            self.assertAlmostEqual(result['0']['cluster_weight'], 100 / 120)
            self.assertEqual(result['0']['multiplier'], 10)
            self.assertEqual(result['2']['multiplier'], 1)

    def test_labels_missing_truncated_unknown_and_nonmember_representative_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            outputs(root)
            for text in (None, '0 0\n1 0\n', '0 0\n8 0\n1 0\n', '1 0\n0 0\n0 0\n',
                         '0 nan\n0 0\n1 0\n'):
                with self.subTest(labels=text):
                    path = root / 'labels0'
                    if text is None:
                        path.unlink(missing_ok=True)
                    else:
                        path.write_text(text)
                    with self.assertRaises((ValueError, FileNotFoundError)):
                        build_looppoint_metadata(profiles(), root / 'simpoints0', root / 'weights0')

    def test_weights_must_match_membership_and_clusters_have_unique_representatives(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            outputs(root)
            for points, weights in [('0 0\n2 1\n', '0.5 0\n0.5 1\n'),
                                    ('-1 0\n2 1\n', '0.666667 0\n0.333333 1\n'),
                                    ('0 0\n1 0\n2 1\n', '0.666667 0\n0.333333 1\n')]:
                (root / 'simpoints0').write_text(points)
                (root / 'weights0').write_text(weights)
                with self.assertRaises(ValueError):
                    build_looppoint_metadata(profiles(), root / 'simpoints0', root / 'weights0')

    def test_shared_warmup_target_is_saved_once_with_explicit_alias(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            outputs(root)
            (root / 'simpoints0').write_text('0 0\n1 1\n')
            (root / 'labels0').write_text('0 0\n1 0\n0 0.1\n')
            write_profile(root / 'profile.jsonl')
            result = write_metadata(root / 'profile.jsonl', root / 'simpoints0',
                                    root / 'weights0', root / 'looppoint.json',
                                    root / 'targets.tsv')
            self.assertEqual(result['0']['checkpoint_region'], '0')
            self.assertEqual(result['1']['checkpoint_region'], '0')
            self.assertEqual((root / 'targets.tsv').read_text(), '0\t0x100\t1\tpc\n')

    def test_configurable_warmup_and_no_silent_prefix_for_first_region(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            outputs(root)
            result = build_looppoint_metadata(profiles(), root / 'simpoints0', root / 'weights0',
                                               warmup_regions=2)
            self.assertNotIn('warmup', result['0'])
            self.assertEqual(result['0']['warmup_region_count'], 0)
            self.assertEqual(result['2']['warmup']['start']['count'], '1')
            self.assertEqual(result['2']['warmup_region_count'], 2)
            result = build_looppoint_metadata(profiles(), root / 'simpoints0', root / 'weights0',
                                               warmup_regions=0)
            self.assertNotIn('warmup', result['2'])
            with self.assertRaises(ValueError):
                build_looppoint_metadata(profiles(), root / 'simpoints0', root / 'weights0',
                                          warmup_regions=-1)


class IndependentMiddleTests(unittest.TestCase):
    def executable(self, root, *, fail=False, tamper=False):
        path = root / 'simpoint'
        path.write_text('#!/usr/bin/env python3\nimport pathlib, sys\n'
                        'args = sys.argv[1:]\n'
                        'def arg(name): return pathlib.Path(args[args.index(name)+1])\n'
                        + ('sys.exit(7)\n' if fail else '')
                        + 'arg("-saveSimpoints").write_text("0 0\\n2 1\\n")\n'
                        'arg("-saveSimpointWeights").write_text("0.666667 0\\n0.333333 1\\n")\n'
                        'arg("-saveLabels").write_text("0 0\\n0 0.1\\n1 0\\n")\n'
                        + ('arg("-loadFVFile").write_bytes(b"corrupt")\n' if tamper else ''))
        path.chmod(0o755)
        return path

    def test_external_profile_runs_without_qemu_frontend_or_nemu_home(self):
        from looppoint_middle import run_middle_stage
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            profile = root / 'profile.jsonl'
            write_profile(profile)
            original = profile.read_bytes()
            binary = self.executable(root)
            result = run_middle_stage(profile_path=profile, output_dir=root / 'out',
                                      simpoint_bin=binary, warmup_regions=2)
            self.assertEqual(result['0']['multiplier'], 10)
            manifest = json.loads((root / 'out' / 'looppoint-middle-manifest.json').read_text())
            self.assertEqual(manifest['status'], 'complete')
            self.assertEqual(manifest['bbv_sha256_before'], manifest['bbv_sha256_after'])
            self.assertEqual(manifest['region_count'], 3)
            self.assertEqual(profile.read_bytes(), original)
            self.assertEqual(len(json.loads((root / 'out' / 'feature-map.json').read_text())), 2)
            with gzip.open(root / 'out' / 'simpoint_bbv.gz', 'rt') as handle:
                self.assertEqual(len(handle.readlines()), 3)
            with self.assertRaises(FileExistsError):
                run_middle_stage(profile_path=profile, output_dir=root / 'out', simpoint_bin=binary)

    def test_suitability_warning_does_not_stop_clustering(self):
        import contextlib
        import io
        from looppoint_middle import run_middle_stage
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            profile = root / 'profile.jsonl'
            write_profile(profile)
            context = {'program_type': 'single_program_multithread',
                       'sampling_method': 'looppoint', 'parallel_structure': 'dynamic_tasks',
                       'feature_policy': {'thread_identity': 'hart'}}
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                result = run_middle_stage(profile_path=profile, output_dir=root / 'out',
                                          simpoint_bin=self.executable(root),
                                          sampling_context=context)
            self.assertEqual(result['0']['multiplier'], 10)
            report = json.loads((root / 'out' / 'compatibility-report.json').read_text())
            self.assertEqual(report['decision'], 'continue')
            self.assertGreater(report['warning_count'], 0)
            self.assertIn('WARNING', stderr.getvalue())
            manifest = json.loads((root / 'out' / 'looppoint-middle-manifest.json').read_text())
            self.assertEqual(manifest['status'], 'complete')
            self.assertEqual(manifest['sampling_context'], context)
            self.assertEqual(manifest['compatibility'], report)
            self.assertTrue((root / 'out' / 'looppoint.targets.tsv').exists())
            self.assertIn('compatibility-report.json', manifest['artifacts_sha256'])

    def test_failed_or_mutating_simpoint_never_leaves_success(self):
        from looppoint_middle import run_middle_stage
        for fail, tamper in ((True, False), (False, True)):
            with self.subTest(fail=fail, tamper=tamper), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                profile = root / 'profile.jsonl'
                write_profile(profile)
                with self.assertRaises((RuntimeError, ValueError)):
                    run_middle_stage(profile_path=profile, output_dir=root / 'out',
                                     simpoint_bin=self.executable(root, fail=fail, tamper=tamper))
                manifest = root / 'out' / 'looppoint-middle-manifest.json'
                self.assertTrue(manifest.exists())
                self.assertEqual(json.loads(manifest.read_text())['status'], 'failed')
                self.assertFalse((root / 'out' / 'looppoint.targets.tsv').exists())

    def test_incomplete_or_invalid_profile_rejected_before_clustering(self):
        from looppoint_middle import run_middle_stage
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            path = root / 'bad.jsonl'
            path.write_text(json.dumps(profiles()[0]) + '\n')
            with self.assertRaises(ValueError):
                run_middle_stage(profile_path=path, output_dir=root / 'out',
                                 simpoint_bin=self.executable(root))
            for bbv in ({}, {'hart2:0x104': 1}, {'hart0:0x104': -1}, {'hart0:0x104': 1.5}):
                rows = profiles()
                rows[0]['bbv'] = bbv
                write_profile(path, rows)
                with self.subTest(bbv=bbv), self.assertRaises(ValueError):
                    run_middle_stage(profile_path=path, output_dir=root / 'out',
                                     simpoint_bin=self.executable(root))

    def test_invalid_marker_and_footer_counts_rejected(self):
        from looppoint_middle import validate_middle_input
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            profile = root / 'bad.jsonl'
            for field, value in (('count', 1.5), ('count', True), ('pc', '-0x10'),
                                 ('hart', True), ('kind', 'unknown')):
                rows = profiles()
                rows[0]['start'][field] = value
                write_profile(profile, rows)
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    validate_middle_input(profile)
            for name, value in (('pre_region_work', -1), ('work', 120.5),
                                ('filtered_total_work', 119), ('filtered_total_work', 121)):
                write_profile(profile)
                lines = profile.read_text().splitlines()
                footer = json.loads(lines[-1])
                footer[name] = value
                lines[-1] = json.dumps(footer)
                profile.write_text('\n'.join(lines)+'\n')
                with self.subTest(footer=name, value=value), self.assertRaises(ValueError):
                    validate_middle_input(profile)


@unittest.skipUnless(os.environ.get('LOOPPOINT_SIMPOINT_BIN'),
                     'set LOOPPOINT_SIMPOINT_BIN for the real SimPoint integration')
class RealSimPointTests(unittest.TestCase):
    def test_real_variable_profile_membership_weights_and_reproducibility(self):
        from looppoint_middle import run_middle_stage, sha256
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            profile = root / 'profile.jsonl'
            write_profile(profile)
            results = [run_middle_stage(profile_path=profile, output_dir=root / str(i),
                                        simpoint_bin=os.environ['LOOPPOINT_SIMPOINT_BIN'])
                       for i in range(2)]
            self.assertEqual(results[0], results[1])
            labels = [int(line.split()[0]) for line in (root / '0/labels0').read_text().splitlines()]
            self.assertEqual(len(labels), 3)
            rows = profiles()
            for item in results[0].values():
                cluster = item['simpoint_cluster']
                expected = sum(sum(row['work']) for i, row in enumerate(rows) if labels[i] == cluster)
                self.assertEqual(item['cluster_work'], expected)
                self.assertAlmostEqual(item['multiplier'] * item['representative_work'], expected)
                self.assertAlmostEqual(item['cluster_weight'], expected / 120)
                self.assertAlmostEqual(item['simpoint_weight'], labels.count(cluster) / 3, places=5)
            self.assertAlmostEqual(sum(x['cluster_weight'] for x in results[0].values()), 1)
            for name in ('simpoint_bbv.gz', 'simpoints0', 'weights0', 'labels0',
                         'looppoint.json', 'looppoint.targets.tsv'):
                self.assertEqual(sha256(root / '0' / name), sha256(root / '1' / name))


if __name__ == '__main__':
    unittest.main()
