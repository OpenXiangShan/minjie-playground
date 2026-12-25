"""Verify real middle -> GCPT -> QEMU restore using the dual-hart lock fixture.

This runner is specific to qemu/tests/looppoint/guest/lock.c and the current
legacy GCPT layout. It does not validate arbitrary OS/device checkpoint state.
"""
import argparse
import json
from pathlib import Path
import shutil
import struct
import subprocess
import time

from looppoint_middle import run_middle_stage, sha256
from step_looppoint import validate_marker_snapshot

PASS = 'LOCK_FIXTURE_PASS owner=1 waiter=1 result=42 iterations=200000'
RAM_BASE = 0x80000000
RAM_SIZE = 64 * 1024 * 1024
STATE_BASE = 0x80300000
HART_STRIDE = 0x100000
PC_OFFSET = 0xecdb8
PRIV_OFFSET = 0xecdc0
GPR_OFFSET = 0xedde0


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def run_command(command, root, name, *, timeout):
    root = Path(root)
    out_path, err_path = root / f'{name}.out', root / f'{name}.err'
    paths = [out_path, err_path, root / f'{name}.command.json', root / f'{name}.status.json']
    if any(path.exists() for path in paths):
        raise FileExistsError(f'refusing to overwrite command evidence: {name}')
    write_json(root / f'{name}.command.json', command)
    started = time.monotonic()
    status = {'returncode': None, 'timed_out': False,
              'stdout_path': str(out_path), 'stderr_path': str(err_path)}
    try:
        with out_path.open('x') as out, err_path.open('x') as err:
            proc = subprocess.run(command, stdout=out, stderr=err, timeout=timeout, check=False)
        status['returncode'] = proc.returncode
        if proc.returncode:
            raise RuntimeError(f'{name} exited {proc.returncode}; inspect {root}')
        return status
    except subprocess.TimeoutExpired:
        status['timed_out'] = True
        raise
    finally:
        status['elapsed_seconds'] = time.monotonic() - started
        write_json(root / f'{name}.status.json', status)


def command_text(record):
    return (Path(record['stdout_path']).read_text(errors='replace') + '\n' +
            Path(record['stderr_path']).read_text(errors='replace'))


def require_guest_success(record):
    text = command_text(record)
    if (record['returncode'] != 0 or record['timed_out'] or PASS not in text or
            'GOOD TRAP' not in text.upper() or 'BAD TRAP' in text.upper() or
            'LOCK_FIXTURE_FAIL' in text):
        raise ValueError(f'guest did not complete correctly: {record["stdout_path"]}')


def decode_snapshot(data, symbols, marker):
    if len(data) != RAM_SIZE:
        raise ValueError('GCPT does not contain the expected 64 MiB RAM extent')

    def u64(address):
        return struct.unpack_from('<Q', data, address - RAM_BASE)[0]

    harts = []
    for hart in range(2):
        state = STATE_BASE + hart * HART_STRIDE
        record = {'hart': hart, 'pc': u64(state + PC_OFFSET),
                  'priv': u64(state + PRIV_OFFSET), 's2': u64(state + GPR_OFFSET + 18 * 8)}
        if record['priv'] != 1 or record['s2'] != 0x12345000 + hart:
            raise ValueError(f'hart {hart} state/canary mismatch')
        harts.append(record)
    if marker['kind'] != 'taken' or harts[0]['pc'] != symbols['owner_marker']:
        raise ValueError('lock fixture owner was not saved at its taken-loop destination')
    if not symbols['waiter_lock'] <= harts[1]['pc'] < symbols['main']:
        raise ValueError('waiter was not saved in lock contention')
    values = {name: u64(symbols[name]) for name in
              ('lock_word', 'waiting', 'shared_result', 'owner_iterations')}
    if (values['lock_word'], values['waiting'], values['shared_result']) != (1, 1, 41):
        raise ValueError('shared state is not the expected owner/waiter lock state')
    if values['owner_iterations'] != int(marker['branch_count']):
        raise ValueError('saved owner progress does not match the marker occurrence')
    return {'harts': harts, 'shared_state_before': values}


def verify(*, qemu, simpoint_bin, restorer, workload_bin, workload_elf,
           profile, output_dir, timeout=30):
    paths = {name: Path(path).resolve() for name, path in
             {'qemu': qemu, 'simpoint_bin': simpoint_bin, 'restorer': restorer,
              'workload_bin': workload_bin, 'workload_elf': workload_elf, 'profile': profile}.items()}
    for name, path in paths.items():
        if not path.is_file():
            raise FileNotFoundError(f'{name}: {path}')
    if timeout <= 0:
        raise ValueError('timeout must be positive; timeouts are failures')
    root = Path(output_dir).resolve()
    # A new directory ensures no evidence can be inherited from an older run.
    root.mkdir(parents=True, exist_ok=False)
    result = {'status': 'running', 'scope': 'dual_hart_lock_fixture_qemu_functional',
              'emu_modified': False, 'performance_measured': False,
              'profile_origin': 'externally supplied complete profile; frontend algorithm is not rerun',
              'inputs': {name: {'path': str(path), 'sha256': sha256(path)}
                         for name, path in paths.items()}}
    started = time.monotonic()
    write_json(root / 'result.json', result)
    try:
        # Archive exact guest/restorer inputs; all commands below use these copies.
        for name, filename in (('workload_bin', 'lock.bin'), ('workload_elf', 'lock.elf'),
                               ('restorer', 'restorer-prefix.bin')):
            target = root / filename
            shutil.copyfile(paths[name], target)
            if sha256(target) != result['inputs'][name]['sha256']:
                raise ValueError(f'{name} changed while being archived')
            paths[name] = target
        symbol_record = run_command(['riscv64-linux-gnu-nm', '-n', str(paths['workload_elf'])],
                                    root, 'symbols', timeout=timeout)
        symbols = {}
        for line in Path(symbol_record['stdout_path']).read_text().splitlines():
            fields = line.split()
            if len(fields) == 3:
                symbols[fields[2]] = int(fields[0], 16)
        for name in ('owner_marker', 'waiter_lock', 'main', 'lock_word', 'waiting',
                     'shared_result', 'owner_iterations'):
            if name not in symbols:
                raise ValueError(f'not the expected lock fixture ELF: missing {name}')
        base = [str(paths['qemu']), '-m', '64M', '-smp', '2', '-cpu',
                'rv64,v=false,h=false,smstateen=true', '-nographic', '-monitor', 'none',
                '-accel', 'tcg,thread=multi']
        baseline = run_command(base + ['-M', 'nemu', '-bios', str(paths['workload_bin'])],
                               root, 'baseline', timeout=timeout)
        require_guest_success(baseline)
        result['baseline'] = baseline
        metadata = run_middle_stage(profile_path=paths['profile'], output_dir=root / 'middle',
                                    simpoint_bin=paths['simpoint_bin'])
        result['representative_count'] = len(metadata)
        config = (f'nemu,workload=lock,output-base-dir={root},config-name=cpt,'
                  f'checkpoint-mode=LoopPointCheckpoint,looppoint-targets={root / "middle/looppoint.targets.tsv"}')
        result['generation'] = run_command(base + ['-M', config, '-bios', str(paths['workload_bin'])],
                                            root, 'generate', timeout=timeout)
        expected = {item['checkpoint_region'] for item in metadata.values()}
        actual = {p.parent.name for p in (root / 'cpt/lock').glob('*/*_1.zstd')}
        if actual != expected:
            raise ValueError(f'GCPT set mismatch: expected={expected}, actual={actual}')
        snapshots = []
        for checkpoint in sorted(expected, key=int):
            members = {rid: item for rid, item in metadata.items()
                       if item['checkpoint_region'] == checkpoint}
            item = next(iter(members.values()))
            marker = item.get('warmup', {}).get('start', item['simulation']['start'])
            cpt = root / f'cpt/lock/{checkpoint}/_{checkpoint}_1.zstd'
            sidecar = Path(str(cpt) + '.markers.json')
            for member in members.values():
                validate_marker_snapshot(sidecar, member.get('warmup', {}).get(
                    'start', member['simulation']['start']))
            raw_path = root / f'snapshot-{checkpoint}.ram'
            with raw_path.open('xb') as raw:
                subprocess.run(['zstd', '-dc', str(cpt)], stdout=raw, check=True, timeout=timeout)
            data = raw_path.read_bytes()
            details = decode_snapshot(data, symbols, marker)
            restore = run_command(base + ['-M', f'nemu,checkpoint={cpt},gcpt-restore={paths["restorer"]}'],
                                  root, f'restore-{checkpoint}', timeout=timeout)
            require_guest_success(restore)
            snapshots.append({'checkpoint_region': checkpoint, 'representatives': list(members),
                              'marker': marker, 'checkpoint_sha256': sha256(cpt),
                              'sidecar_sha256': sha256(sidecar), **details, 'restore': restore,
                              'shared_result_after': 42})
            # The guest must reject a damaged hart 1 register after restore.
            if len(snapshots) == 1:
                damaged = bytearray(data)
                address = STATE_BASE + HART_STRIDE + GPR_OFFSET + 18 * 8
                struct.pack_into('<Q', damaged, address - RAM_BASE, 0)
                corrupt = root / 'corrupt-hart1-s2.zstd'
                with corrupt.open('xb') as out:
                    subprocess.run(['zstd', '-q', '-c'], input=damaged, stdout=out,
                                   check=True, timeout=timeout)
                negative = run_command(base + ['-M', f'nemu,checkpoint={corrupt},gcpt-restore={paths["restorer"]}'],
                                       root, 'negative-corrupt-register', timeout=timeout)
                text = command_text(negative)
                if ('LOCK_FIXTURE_FAIL' not in text or 'BAD TRAP 99' not in text.upper()
                        or PASS in text):
                    raise ValueError('damaged hart register was not detected by the guest')
                result['negative_control'] = {'detected': True, 'command': negative}
            raw_path.unlink()
        result['snapshots'] = snapshots
        result['checkpoint_count'] = len(snapshots)
        result['restored_representative_count'] = sum(len(s['representatives']) for s in snapshots)
        result['status'] = 'pass'
        return result
    except Exception as exc:
        result['status'] = 'failed'
        result['error'] = f'{type(exc).__name__}: {exc}'
        raise
    finally:
        result['elapsed_seconds'] = time.monotonic() - started
        write_json(root / 'result.json', result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'simpoint-bin', 'restorer', 'workload-bin', 'workload-elf', 'profile', 'output-dir'):
        parser.add_argument(f'--{name}', required=True)
    parser.add_argument('--timeout', type=float, default=30)
    args = parser.parse_args()
    result = verify(**vars(args))
    print(json.dumps({'status': result['status'], 'representative_count': result['representative_count'],
                      'checkpoint_count': result['checkpoint_count'],
                      'elapsed_seconds': result['elapsed_seconds']}, indent=2))


if __name__ == '__main__':
    main()
