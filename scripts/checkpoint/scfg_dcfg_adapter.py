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


def build_command(*, pipeline_source, root, workload, qemu, source=None,
                  image=None, loop_method='dcfg', tcg='multi', through='maps',
                  resume=False, review=None, restorer=None, performance_backend=None,
                  rules=None, validation_repetitions=2, mark_validation_repetitions=3,
                  region_repetitions=1):
    if loop_method not in ('scfg', 'dcfg') or tcg not in ('single', 'multi') or through not in THROUGH:
        raise ValueError('unsupported discovery/execution/stage selection')
    if not workload or '/' in workload or workload in ('.', '..'):
        raise ValueError('one explicit workload name required')
    if (validation_repetitions < 1 or region_repetitions < 1 or
            mark_validation_repetitions < 3):
        raise ValueError('positive repetitions and at least three mark validations required')
    pipeline = Path(pipeline_source).expanduser().resolve()
    entry = _file(pipeline / 'looppoint.py', 'existing pipeline entry')
    _file(pipeline / 'lp_pipeline/cli.py', 'existing pipeline CLI')
    qemu = _file(qemu, 'QEMU', executable=True)
    root = Path(root).expanduser().resolve()
    command = [sys.executable, '-B', str(entry), '--root', str(root),
               '--workload', workload, '--qemu', str(qemu), '--loop-method', loop_method,
               '--tcg', tcg, '--through', through,
               '--validation-repetitions', str(validation_repetitions),
               '--mark-validation-repetitions', str(mark_validation_repetitions),
               '--region-repetitions', str(region_repetitions)]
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
                        ('--performance-backend', performance_backend), ('--rules', rules)]:
        if value is not None:
            command += [flag, str(_file(value, flag))]
    return command


def implementation_identity(pipeline):
    """Bind the external implementation; do not import algorithms into minjie."""
    pipeline = Path(pipeline).resolve()
    files = [p for p in pipeline.rglob('*') if p.is_file() and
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


def run(**options):
    command = build_command(**options)
    root = Path(options['root']).expanduser().resolve()
    state = root.with_name(root.name + '.minjie')
    state.mkdir(parents=True, exist_ok=True)
    with (state / 'controller.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        resume = options.get('resume', False)
        if not resume and (root.exists() or (state / 'binding.json').exists()):
            raise ValueError('new output root required; use --resume for an existing run')
        pipeline = Path(options['pipeline_source']).expanduser().resolve()
        identity = implementation_identity(pipeline)
        binding = {'pipeline_source': str(pipeline), 'implementation': identity,
                   'qemu': str(Path(options['qemu']).expanduser().resolve()),
                   'qemu_sha256': sha(options['qemu']), 'workload': options['workload'],
                   'root': str(root), 'loop_method': options.get('loop_method', 'dcfg'),
                   'tcg': options.get('tcg', 'multi'),
                   'validation_repetitions': options.get('validation_repetitions', 2),
                   'mark_validation_repetitions': options.get('mark_validation_repetitions', 3),
                   'region_repetitions': options.get('region_repetitions', 1)}
        if resume:
            if not (state / 'binding.json').is_file():
                raise ValueError('no minjie binding for this root; explicit migration is required')
            saved = json.loads((state / 'binding.json').read_text())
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
        for label in ('image', 'rules', 'restorer', 'performance_backend'):
            value = options.get(label)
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
        write_json(attempt / 'command.json', command)
        # No global timeout: the upstream pipeline owns its validation policies.
        with (attempt / 'stdout.log').open('x') as out, (attempt / 'stderr.log').open('x') as err:
            process = subprocess.Popen(command, stdout=out, stderr=err)
            write_json(attempt / 'process.json', {'pid': process.pid, 'status': 'RUNNING'})
            rc = process.wait()
        write_json(attempt / 'process.json', {'pid': process.pid, 'returncode': rc, 'status': 'EXITED'})
        if rc:
            result = {'status': 'FAIL', 'stage_complete': False, 'returncode': rc,
                      'attempt': str(attempt), 'algorithm_owner': 'external SCFG/DCFG pipeline'}
            write_json(attempt / 'result.json', result)
            write_json(state / 'result.json', result)
            raise RuntimeError(f'external pipeline failed ({rc}); inspect {attempt}')
        if identity != implementation_identity(pipeline):
            raise ValueError('external pipeline implementation changed during execution')
        if sha(options['qemu']) != binding['qemu_sha256']:
            raise ValueError('QEMU changed during execution')
        for label, item in dependencies.items():
            if sha(item['path']) != item['sha256']:
                raise ValueError(f'dependency changed during execution: {label}')
        maps = root / 'maps-stage.json'
        if maps.is_file() and json.loads(maps.read_text()).get('method') != binding['loop_method']:
            raise ValueError('external pipeline returned another SCFG/DCFG method')
        receipt = root / 'result.json'
        result = check_result(root, json.loads(receipt.read_text()) if receipt.is_file() else None,
                              options.get('through', 'maps'))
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
    for name in ('source', 'image', 'review', 'restorer', 'performance-backend', 'rules'):
        parser.add_argument('--' + name, type=Path)
    parser.add_argument('--loop-method', choices=('scfg', 'dcfg'), default='dcfg')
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
