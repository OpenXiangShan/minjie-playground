#!/usr/bin/env python3
"""Minjie entry for the external source-bound SCFG/DCFG LoopPoint pipeline.

This adapter does not discover, filter, classify or regroup loops. The external
pipeline owns loops.json, read-only review, region boundaries, weights and
checkpoint validation. No workload timeout or fabricated review is introduced.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

THROUGH = ('maps', 'regions', 'checkpoints', 'performance')


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def write_json(path, data):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + '.pending')
    temporary.write_text(json.dumps(data, indent=2) + '\n')
    temporary.replace(path)


def _file(value, label, executable=False):
    if value is None:
        raise ValueError(f'{label} is required')
    path = Path(value).expanduser().resolve()
    if not path.is_file() or (executable and not os.access(path, os.X_OK)):
        raise ValueError(f'{label} is not a readable file/executable: {path}')
    if not os.access(path, os.R_OK):
        raise ValueError(f'{label} is not readable: {path}')
    return path


def _sync_selection(rules, sync_rules, sync_rules_mode):
    if rules is not None and sync_rules is not None:
        raise ValueError('pass only one of --rules and --sync-rules')
    path = rules if rules is not None else sync_rules
    if sync_rules_mode is not None and (sync_rules_mode != 'replace' or path is None):
        raise ValueError('no default or merged catalog; supply --sync-rules FILE or omit it')
    return _file(path, 'sync rules') if path is not None else None


def build_command(*, pipeline_source, root, workload, qemu, source=None,
                  image=None, loop_method='dcfg', tcg='multi', through='maps',
                  resume=False, review=None, restorer=None, performance_backend=None,
                  rules=None, sync_rules=None, sync_rules_mode=None,
                  validation_repetitions=2, mark_validation_repetitions=3,
                  region_repetitions=1, validation_mode='targeted', warmup_regions=3):
    if validation_mode not in ('targeted', 'full') or type(warmup_regions) is not int or warmup_regions < 0:
        raise ValueError('invalid validation mode or warmup length')
    if loop_method not in ('scfg', 'dcfg') or tcg not in ('single', 'multi') or through not in THROUGH:
        raise ValueError('unsupported discovery/execution/stage selection')
    if not workload or '/' in workload or workload in ('.', '..'):
        raise ValueError('one explicit workload name required')
    if (validation_repetitions < 1 or region_repetitions < 1 or
            mark_validation_repetitions < 3):
        raise ValueError('positive repetitions and at least three mark validations required')
    catalog = _sync_selection(rules, sync_rules, sync_rules_mode)
    pipeline = Path(pipeline_source).expanduser().resolve()
    entry = _file(pipeline / 'looppoint.py', 'existing pipeline entry')
    _file(pipeline / 'lp_pipeline/cli.py', 'existing pipeline CLI')
    qemu = _file(qemu, 'QEMU', executable=True)
    root = Path(root).expanduser().resolve()
    command = [sys.executable, '-B', str(entry), '--root', str(root),
               '--workload', workload, '--qemu', str(qemu), '--loop-method', loop_method,
               '--tcg', tcg, '--through', through,
               '--validation-mode', validation_mode, '--warmup-regions', str(warmup_regions),
               '--validation-repetitions', str(validation_repetitions),
               '--mark-validation-repetitions', str(mark_validation_repetitions),
               '--region-repetitions', str(region_repetitions)]
    if catalog is not None:
        command += ['--sync-rules', str(catalog), '--sync-rules-mode', 'replace']
    if resume:
        if not root.is_dir():
            raise ValueError('--resume requires the existing external pipeline root')
        command += ['--resume']
    else:
        if source is None or not Path(source).expanduser().is_dir():
            raise ValueError('new run requires the application --source directory')
        image = _file(image, 'image manifest')
        command += ['--source', str(Path(source).expanduser().resolve()), '--image', str(image)]
    if through in ('checkpoints', 'performance'):
        _file(restorer, 'checkpoint restorer')
    if performance_backend is not None and through != 'performance':
        raise ValueError('--performance-backend applies only to --through performance')
    for flag, value in [('--review', review), ('--restorer', restorer),
                        ('--performance-backend', performance_backend)]:
        if value is not None:
            command += [flag, str(_file(value, flag))]
    return command


def implementation_identity(pipeline):
    """Bind the external implementation; do not import algorithms into minjie."""
    pipeline = Path(pipeline).resolve()
    # The optional example is not an implementation dependency. An explicitly
    # supplied catalog is hashed separately, just like an external input.
    files = [p for p in pipeline.rglob('*') if p != pipeline/'map_rules.json' and p.is_file() and
             p.suffix in ('.py', '.c', '.h', '.json') and
             '__pycache__' not in p.parts and '.git' not in p.parts]
    return {str(p.relative_to(pipeline)): sha(p) for p in sorted(files)}


def check_result(root, result, through):
    if not isinstance(result, dict):
        raise ValueError('external pipeline exited without a result.json object')
    status = result.get('status')
    if isinstance(status, str) and status.startswith('BLOCKED'):
        return {'status': status, 'stage_complete': False, 'upstream_result': result}
    if through == 'maps':
        receipt = Path(root) / 'maps-stage.json'
        if not receipt.is_file() or not (Path(root) / 'discovery/loops.json').is_file():
            raise ValueError('maps stage did not provide loop inventory and map receipt')
        maps = json.loads(receipt.read_text())
        # Existing maps-stage receipt does not necessarily contain status.
        if maps.get('method') not in ('scfg', 'dcfg'):
            raise ValueError('maps receipt lacks SCFG/DCFG method identity')
        if status not in (None, 'MAPS_GENERATED'):
            raise ValueError(f'unexpected maps result: {status}')
        return {'status': 'MAPS_GENERATED', 'stage_complete': True, 'upstream_result': result}
    expected = {'regions': 'REGIONS_CLUSTERED',
                'checkpoints': 'CHECKPOINTS_RESTORED_REPLAYED',
                'performance': 'QEMU_STAGES_FINISHED'}[through]
    if status != expected:
        raise ValueError(f'external stage did not finish: expected {expected}, got {status}')
    if through == 'performance':
        measurement = Path(root) / 'roi-performance' / result.get('workload', '') / 'comparison.json'
        if not measurement.is_file():
            raise ValueError('no performance measurement/readiness receipt')
        performance = json.loads(measurement.read_text())
        if str(performance.get('status', '')).startswith('BLOCKED'):
            return {'status': performance['status'], 'stage_complete': False,
                    'upstream_result': result, 'performance': performance}
        if performance.get('status') != 'MEASURED':
            raise ValueError('performance receipt does not establish measured results')
    return {'status': expected, 'stage_complete': True, 'upstream_result': result}


def _invoke(command, root, directory):
    write_json(directory / 'command.json', command)
    # Archive a previous result so a zero exit without a new receipt cannot pass.
    receipt = root / 'result.json'
    if receipt.is_file():
        receipt.replace(directory / 'previous-result.json')
    with (directory / 'stdout.log').open('x') as out, (directory / 'stderr.log').open('x') as err:
        process = subprocess.Popen(command, stdout=out, stderr=err)
        write_json(directory / 'process.json', {'pid': process.pid, 'status': 'RUNNING'})
        rc = process.wait()
    write_json(directory / 'process.json', {'pid': process.pid, 'returncode': rc, 'status': 'EXITED'})
    if rc:
        raise subprocess.CalledProcessError(rc, command)
    if not receipt.is_file():
        raise ValueError('pipeline did not publish a fresh result')
    result = json.loads(receipt.read_text())
    if not isinstance(result, dict):
        raise ValueError('pipeline did not return a result object')
    return result


def _dispatch_cluster(root, workload, request, dependencies, state, attempt):
    from step_cluster import run_looppoint_cluster
    base = root / 'cluster-data' / workload
    receipt = base / 'inputs/receipt.json'
    bbv = base / 'inputs/simpoint_bbv.gz'
    exported = json.loads(receipt.read_text())
    if (request.get('workload') != workload or exported.get('workload') != workload or
            exported.get('regions', 0) < 2 or sha(receipt) != request.get('input_sha256') or
            sha(bbv) != exported.get('outputs', {}).get(bbv.name)):
        raise ValueError('invalid or stale QEMU clustering input')
    if 'simpoint_bin' not in dependencies:
        binary = _file(shutil.which('simpoint'), '--simpoint-bin (or simpoint on PATH)', executable=True)
        dependencies['simpoint_bin'] = {'path': str(binary), 'sha256': sha(binary)}
        write_json(state / 'dependencies.json', dependencies)
    binary = dependencies['simpoint_bin']
    if sha(binary['path']) != binary['sha256']:
        raise ValueError('SimPoint executable changed')
    write_json(attempt / 'cluster-request.json', request)
    run_looppoint_cluster(simpoint_bin=binary['path'], bbv=bbv, output=base/'simpoint',
                          workload=workload, input_sha256=request['input_sha256'], log_dir=attempt)


def run(*, simpoint_bin=None, **options):
    if simpoint_bin is not None:
        simpoint_bin = _file(simpoint_bin, 'SimPoint', executable=True)
    root = Path(options['root']).expanduser().resolve()
    state = root.with_name(root.name + '.minjie')
    state.mkdir(parents=True, exist_ok=True)
    with (state / 'controller.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        resume = options.get('resume', False)
        if not resume and (root.exists() or (state / 'binding.json').exists()):
            raise ValueError('new output root required; use --resume for an existing run')
        catalog = _sync_selection(options.pop('rules',None),options.get('sync_rules'),options.get('sync_rules_mode'))
        mode = 'replace' if catalog is not None else 'none'
        options.update(sync_rules=catalog)
        command = build_command(**options)
        pipeline = Path(options['pipeline_source']).expanduser().resolve()
        identity = implementation_identity(pipeline)
        binding = {'pipeline_source': str(pipeline), 'implementation': identity,
                   'qemu': str(Path(options['qemu']).expanduser().resolve()),
                   'qemu_sha256': sha(options['qemu']), 'workload': options['workload'],
                   'root': str(root), 'loop_method': options.get('loop_method', 'dcfg'),
                   'tcg': options.get('tcg', 'multi'),
                   'sync_rules_mode': mode, 'sync_rules': str(catalog) if catalog else None,
                   'validation_mode': options.get('validation_mode', 'targeted'),
                   'warmup_regions': options.get('warmup_regions', 3),
                   'controller_sha256': sha(__file__),
                   'cluster_step_sha256': sha(Path(__file__).with_name('step_cluster.py')),
                   'validation_repetitions': options.get('validation_repetitions', 2),
                   'mark_validation_repetitions': options.get('mark_validation_repetitions', 3),
                   'region_repetitions': options.get('region_repetitions', 1)}
        if resume:
            if not (state / 'binding.json').is_file():
                raise ValueError('no minjie binding for this root; explicit migration is required')
            saved = json.loads((state / 'binding.json').read_text())
            if saved.get('sync_rules_mode') != mode or saved.get('sync_rules') != binding['sync_rules']:
                raise ValueError('resume must repeat the original sync rule selection; do not mix maps')
            if saved != binding:
                raise ValueError('resume implementation/QEMU/method/TCG/repetition identity changed')
        else:
            write_json(state / 'binding.json', binding)
        # Input paths remain bound even when a resume command omits --image.
        # New stage dependencies (e.g. restorer) may be added once, never changed.
        dependency_path = state / 'dependencies.json'
        dependencies = json.loads(dependency_path.read_text()) if dependency_path.is_file() else {}
        for label, item in dependencies.items():
            if not Path(item['path']).is_file() or sha(item['path']) != item['sha256']:
                raise ValueError(f'resume dependency changed: {label}')
        for label in ('image', 'sync_rules', 'restorer', 'performance_backend', 'simpoint_bin'):
            value = simpoint_bin if label == 'simpoint_bin' else options.get(label)
            if value is None:
                continue
            item = {'path': str(Path(value).expanduser().resolve()), 'sha256': sha(value)}
            if label in dependencies and dependencies[label] != item:
                raise ValueError(f'resume dependency identity changed: {label}')
            dependencies[label] = item
        write_json(dependency_path, dependencies)
        index = len(list(state.glob('attempt-*')))
        attempt = state / f'attempt-{index:04d}'
        attempt.mkdir(exist_ok=False)

        def verify_binding():
            if (sha(__file__) != binding['controller_sha256'] or
                    sha(Path(__file__).with_name('step_cluster.py')) != binding['cluster_step_sha256']):
                raise ValueError('Minjie controller changed during execution')
            if identity != implementation_identity(pipeline) or sha(options['qemu']) != binding['qemu_sha256']:
                raise ValueError('pipeline or QEMU changed during execution')
            for label, item in dependencies.items():
                if sha(item['path']) != item['sha256']:
                    raise ValueError(f'dependency changed during execution: {label}')
            maps = root / 'maps-stage.json'
            if maps.is_file():
                data = json.loads(maps.read_text())
                if (data.get('sync_rules_mode', mode) != mode or data.get('method') != binding['loop_method'] or
                        data.get('validation_mode', binding['validation_mode']) != binding['validation_mode']):
                    raise ValueError('upstream returned a different discovery or validation mode')

        through = options.get('through', 'maps')
        try:
            upstream = _invoke(command, root, attempt)
            verify_binding()
            if through != 'maps' and upstream.get('status') == 'CLUSTER_INPUT_READY':
                _dispatch_cluster(root, options['workload'], upstream, dependencies, state, attempt)
                verify_binding()
                # Resume from the frozen canonical profile. Never repeat discovery or profiling.
                continuation = attempt / 'consume-cluster'
                continuation.mkdir()
                command = build_command(**{**options, 'resume': True})
                upstream = _invoke(command, root, continuation)
                verify_binding()
            result = check_result(root, upstream, through)
            if result['stage_complete'] and through != 'maps':
                cluster = root / 'clusters' / options['workload']
                if (cluster / 'looppoint.json').is_file():
                    result.update(metadata=str(cluster / 'looppoint.json'),
                                  targets=str(cluster / 'looppoint.targets.tsv'))
        except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
            failure = dict(status='FAIL', stage_complete=False, attempt=str(attempt), error=str(error),
                           returncode=getattr(error, 'returncode', None))
            write_json(attempt / 'result.json', failure)
            write_json(state / 'result.json', failure)
            if isinstance(error, subprocess.CalledProcessError):
                raise RuntimeError(f'external pipeline failed ({error.returncode}); inspect {attempt}') from error
            raise
        result.update(algorithm_owner='external SCFG/DCFG pipeline', root=str(root), attempt=str(attempt),
                      loops=str(root / 'discovery/loops.json'),
                      classification=str(root / 'validation/loop-classification.json'),
                      review_required='owned by upstream pipeline; adapter never authors or bypasses review')
        write_json(attempt / 'result.json', result)
        write_json(state / 'result.json', result)
        return result


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('pipeline-source', 'root', 'workload', 'qemu'):
        parser.add_argument('--' + name, required=True, type=str if name == 'workload' else Path)
    rules = parser.add_mutually_exclusive_group()
    rules.add_argument('--rules', type=Path, help='alias for --sync-rules')
    rules.add_argument('--sync-rules', type=Path, help='optional JSON: use only these static sync rules; omitted means no rules')
    parser.add_argument('--sync-rules-mode', choices=('replace',), help=argparse.SUPPRESS)
    for name in ('source', 'image', 'review', 'restorer', 'performance-backend'):
        parser.add_argument('--' + name, type=Path)
    parser.add_argument('--loop-method', choices=('scfg', 'dcfg'), default='dcfg')
    parser.add_argument('--validation-mode', choices=('targeted','full'), default='targeted')
    parser.add_argument('--warmup-regions', type=int, default=3)
    parser.add_argument('--simpoint-bin', type=Path, help='SimPoint executable for multi-region profiles (default: PATH)')
    parser.add_argument('--tcg', choices=('single', 'multi'), default='multi')
    parser.add_argument('--through', choices=THROUGH, default='maps')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--validation-repetitions', type=int, default=2)
    parser.add_argument('--mark-validation-repetitions', type=int, default=3)
    parser.add_argument('--region-repetitions', type=int, default=1)
    return parser


def main(argv=None):
    parser = build_parser()
    options = vars(parser.parse_args(argv))
    try:
        result = run(**options)
    except (ValueError, OSError, RuntimeError) as error:
        print(f'LoopPoint SCFG/DCFG adapter: {error}', file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0 if result['stage_complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
