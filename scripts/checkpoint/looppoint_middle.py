"""Consume a complete frontend profile without rerunning loop discovery."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

from sampling_compatibility import check_sampling_compatibility, emit_compatibility_warnings

from looppoint_metadata import (build_profile_report, build_looppoint_metadata,
                                validate_complete_profile, write_metadata,
                                write_simpoint_bbv)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False) + '\n',
                          encoding='utf-8')


def validate_middle_input(profile_path):
    rows = validate_complete_profile(profile_path)
    records = [json.loads(line) for line in Path(profile_path).read_text().splitlines() if line.strip()]
    footer = records[-1]
    for name in ('regions', 'work', 'raw_work', 'total_work', 'filtered_total_work',
                 'pre_region_work', 'post_region_work'):
        if name in footer and (type(footer[name]) is not int or footer[name] < 0):
            raise ValueError(f'footer {name} must be a non-negative integer')
    filtered_total = footer.get('filtered_total_work')
    if filtered_total is not None:
        covered = sum(sum(row['work']) for row in rows)
        prepost = footer.get('pre_region_work', 0) + footer.get('post_region_work', 0)
        if not covered <= filtered_total <= covered + prepost:
            raise ValueError('filtered_total_work is inconsistent with covered/pre/post work')
    for i, row in enumerate(rows):
        if type(row.get('index')) is not int or row['index'] != i:
            raise ValueError('profile indices must be contiguous from zero')
        for name in ('work', 'raw_work', 'excluded_work'):
            if name not in row and name != 'work':
                continue
            counts = row.get(name)
            if (not isinstance(counts, list) or len(counts) != 2 or
                    any(type(x) is not int or x < 0 for x in counts)):
                raise ValueError(f'{name} must contain two non-negative integer hart counts')
        if sum(row['work']) <= 0:
            raise ValueError('zero-work regions cannot represent execution')
        raw = row.get('raw_work', row['work'])
        if ('excluded_work' in row and
                row['excluded_work'] != [raw[h] - row['work'][h] for h in range(2)]):
            raise ValueError('excluded_work does not match raw minus filtered work')
        bbv = row.get('bbv')
        if not isinstance(bbv, dict) or not bbv:
            raise ValueError('each region requires a non-empty filtered per-hart BBV')
        for key, count in bbv.items():
            if (not re.fullmatch(r'hart[01]:0x[0-9a-f]+', key) or
                    type(count) is not int or count <= 0):
                raise ValueError('invalid per-hart BBV feature or count')
        if any(row['work'][h] == 0 and any(k.startswith(f'hart{h}:') for k in bbv)
               for h in range(2)):
            raise ValueError('BBV contains features for a zero-work hart')
    # Reuse full marker validation before launching a potentially expensive process.
    from looppoint_metadata import _marker
    for row in rows:
        for edge in ('start', 'end'):
            _marker(row, edge)
    return rows


def run_middle_stage(*, profile_path, output_dir, simpoint_bin, warmup_regions=1,
                     cpu_bind=None, mem_bind=None, sampling_context=None):
    profile_path = Path(profile_path).resolve()
    rows = validate_middle_input(profile_path)
    compatibility = (check_sampling_compatibility(sampling_context)
                     if sampling_context is not None else None)
    if compatibility is not None:
        if sampling_context.get('sampling_method') not in (None, 'looppoint'):
            compatibility['warnings'].append({
                'severity': 'warning', 'code': 'IMPLEMENTATION_ADAPTER_MISMATCH',
                'message': '当前执行入口仍是双 hart LoopPoint adapter；声明其他方法不会自动切换 parser 或 backend。',
                'fields': ['sampling_method']})
            compatibility['warning_count'] = len(compatibility['warnings'])
        emit_compatibility_warnings(compatibility)
    if type(warmup_regions) is not int or warmup_regions < 0:
        raise ValueError('warmup_regions must be a non-negative integer')
    binary_name = shutil.which(str(simpoint_bin))
    if binary_name is None:
        raise FileNotFoundError(f'SimPoint executable not found: {simpoint_bin}')
    binary = Path(binary_name).resolve()
    output = Path(output_dir).resolve()
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(f'middle output must be empty: {output}')
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / 'looppoint-middle-manifest.json'
    manifest = {
        'schema_version': 1, 'status': 'running',
        'implementation_adapter': 'looppoint_dual_hart_v1',
        'sampling_context': sampling_context, 'compatibility': compatibility,
        'started_at': datetime.now(timezone.utc).isoformat(),
        'source_profile': str(profile_path), 'source_profile_sha256': sha256(profile_path),
        'region_count': len(rows), 'harts': 2,
        'implementation_sha256': {name: sha256(Path(__file__).with_name(name))
                                  for name in ('looppoint_middle.py', 'looppoint_metadata.py',
                                               'sampling_compatibility.py')},
        'filter_policy': 'consume frontend filtered bbv/work without additional filtering',
        'profile_completion': 'producer complete footer and work totals validated',
        'simpoint_binary': str(binary), 'simpoint_log': 'cluster.out.log', 'simpoint_binary_sha256': sha256(binary),
        'parameters': {'dim': 100, 'maxK': 50, 'numInitSeeds': 5, 'iters': 1000,
                       'seedkm': 123456, 'seedproj': 654321, 'fixedLength': 'on'},
        'simpoint_weight_basis': 'region_count', 'metadata_weight_basis': 'filtered_work',
        'multiplier_definition': 'cluster_filtered_work / representative_filtered_work',
        'warmup': {'policy': 'preceding_regions', 'requested_regions': warmup_regions,
                   'performance_validated': False},
    }
    _json(manifest_path, manifest)
    started = time.monotonic()
    try:
        if compatibility is not None:
            _json(output / 'compatibility-report.json', compatibility)
        archived_profile = output / 'looppoint-regions.jsonl'
        shutil.copyfile(profile_path, archived_profile)
        # Parse the archived bytes as well, rejecting concurrent source edits.
        if sha256(archived_profile) != manifest['source_profile_sha256']:
            raise ValueError('frontend profile changed while being archived')
        rows = validate_middle_input(archived_profile)
        bbv = output / 'simpoint_bbv.gz'
        feature_ids = write_simpoint_bbv(rows, bbv)
        _json(output / 'feature-map.json', feature_ids)
        manifest['bbv_sha256_before'] = sha256(bbv)
        command = [str(binary), '-loadFVFile', str(bbv), '-inputVectorsGzipped',
                   '-saveSimpoints', str(output / 'simpoints0'),
                   '-saveSimpointWeights', str(output / 'weights0'),
                   '-saveLabels', str(output / 'labels0'),
                   '-dim', '100', '-maxK', '50', '-numInitSeeds', '5',
                   '-iters', '1000', '-seedkm', '123456', '-seedproj', '654321',
                   '-fixedLength', 'on']
        if cpu_bind is not None or mem_bind is not None:
            prefix = ['numactl']
            if cpu_bind is not None:
                prefix.append(f'--cpunodebind={cpu_bind}')
            if mem_bind is not None:
                prefix.append(f'--membind={mem_bind}')
            command = prefix + command
        manifest['command'] = command
        _json(manifest_path, manifest)
        with (output / 'cluster.out.log').open('w') as out, (output / 'cluster.err.log').open('w') as err:
            result = subprocess.run(command, stdout=out, stderr=err, check=False)
        manifest['simpoint_returncode'] = result.returncode
        if result.returncode:
            raise RuntimeError(f'SimPoint failed ({result.returncode}); inspect {output}')
        manifest['bbv_sha256_after_cluster'] = sha256(bbv)
        if manifest['bbv_sha256_after_cluster'] != manifest['bbv_sha256_before']:
            raise ValueError('SimPoint clustering input changed during clustering')
        if sha256(archived_profile) != manifest['source_profile_sha256']:
            raise ValueError('archived frontend profile changed during clustering')
        # Validate all outputs before publishing checkpoint targets.
        build_looppoint_metadata(rows, output / 'simpoints0', output / 'weights0',
                                  labels_path=output / 'labels0', warmup_regions=warmup_regions)
        metadata = write_metadata(
            archived_profile, output / 'simpoints0', output / 'weights0',
            output / 'looppoint.json', output / 'looppoint.targets.tsv',
            labels_path=output / 'labels0', warmup_regions=warmup_regions)
        manifest['bbv_sha256_after'] = sha256(bbv)
        if manifest['bbv_sha256_after'] != manifest['bbv_sha256_before']:
            raise ValueError('metadata generation changed the clustering input')
        report = build_profile_report(archived_profile, metadata)
        report['weight_basis'] = 'filtered_work'
        report['simpoint_weight_basis'] = 'region_count'
        _json(output / 'looppoint-profile-report.json', report)
        manifest['representative_count'] = len(metadata)
        manifest['checkpoint_target_count'] = len({x['checkpoint_region'] for x in metadata.values()})
        manifest['artifacts_sha256'] = {
            name: sha256(output / name) for name in (
                'looppoint-regions.jsonl', 'simpoint_bbv.gz', 'feature-map.json',
                'simpoints0', 'weights0', 'labels0', 'looppoint.json',
                'looppoint.targets.tsv', 'looppoint-profile-report.json',
                'cluster.out.log', 'cluster.err.log')}
        if compatibility is not None:
            manifest['artifacts_sha256']['compatibility-report.json'] = sha256(output / 'compatibility-report.json')
        manifest['status'] = 'complete'
        return metadata
    except Exception as exc:
        manifest['status'] = 'failed'
        manifest['error'] = f'{type(exc).__name__}: {exc}'
        # A failed stage must not leave checkpoint targets that look usable.
        (output / 'looppoint.targets.tsv').unlink(missing_ok=True)
        raise
    finally:
        manifest['elapsed_seconds'] = time.monotonic() - started
        _json(manifest_path, manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', required=True)
    parser.add_argument('--output-dir', required=True)
    parser.add_argument('--simpoint-bin', required=True)
    parser.add_argument('--warmup-regions', type=int, default=1)
    parser.add_argument('--cpu-bind')
    parser.add_argument('--mem-bind')
    parser.add_argument('--sampling-context', help='JSON declarations for non-blocking suitability warnings')
    args = parser.parse_args()
    run_middle_stage(profile_path=args.profile, output_dir=args.output_dir,
                     simpoint_bin=args.simpoint_bin, warmup_regions=args.warmup_regions,
                     cpu_bind=args.cpu_bind, mem_bind=args.mem_bind,
                     sampling_context=(json.loads(Path(args.sampling_context).read_text(encoding='utf-8'))
                                       if args.sampling_context else None))


if __name__ == '__main__':
    main()
