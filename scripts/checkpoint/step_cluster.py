import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import random
import subprocess

from generate_checkpoint import cluster_dir
from generate_checkpoint import cluster_log_dir
from generate_checkpoint import load_nemu_paths
from generate_checkpoint import profiling_dir


def max_k_for_workload(workload: str, requested_max_k: int | None = None,
                       exact: bool = False) -> int:
    default_max_k = 100 if workload == "xalancbmk" else 30
    if requested_max_k is None:
        return default_max_k
    if requested_max_k < 1:
        raise ValueError("maxK must be positive")
    return requested_max_k if exact else max(default_max_k, requested_max_k)


def build_cluster_command(*,
                          simpoint_bin: str,
                          archive_root: str,
                          workload: str,
                          cpu_bind: str,
                          mem_bind: str,
                          max_k: int | None,
                          seedkm: int,
                          seedproj: int,
                          num_init_seeds: int = 2,
                          projection_dim: int | None = None,
                          exact_max_k: bool = False) -> list[str]:
    return _simpoint_command(
        simpoint_bin, os.path.join(profiling_dir(archive_root, workload), 'simpoint_bbv.gz'),
        cluster_dir(archive_root, workload), cpu_bind=cpu_bind, mem_bind=mem_bind,
        max_k=max_k_for_workload(workload, max_k, exact=exact_max_k), seedkm=seedkm,
        seedproj=seedproj, num_init_seeds=num_init_seeds, projection_dim=projection_dim)


def _simpoint_command(binary, bbv, output, *, max_k, seedkm, seedproj, num_init_seeds,
                      projection_dim, cpu_bind, mem_bind, labels=False):
    command = []
    if cpu_bind is not None or mem_bind is not None:
        command.append('numactl')
        if cpu_bind is not None:
            command.append(f'--cpunodebind={cpu_bind}')
        if mem_bind is not None:
            command.append(f'--membind={mem_bind}')
    command.extend([str(binary), '-loadFVFile', str(bbv),
                    '-saveSimpoints', os.path.join(output, 'simpoints0'),
                    '-saveSimpointWeights', os.path.join(output, 'weights0'),
                    '-inputVectorsGzipped', '-maxK', str(max_k), '-numInitSeeds', str(num_init_seeds),
                    '-iters', '1000', '-seedkm', str(seedkm), '-seedproj', str(seedproj)])
    if projection_dim is not None:
        command.extend(['-dim', str(projection_dim)])
    if labels:
        command.extend(['-saveLabels', os.path.join(output, 'labels0'), '-fixedLength', 'on'])
    return command


def looppoint_command(binary, bbv, output, cpu_bind=None, mem_bind=None):
    # Preserve the original LoopPoint policy, independent of classic SimPoint defaults.
    return _simpoint_command(binary, bbv, output, max_k=50, seedkm=123456, seedproj=654321,
                             num_init_seeds=5, projection_dim=100, cpu_bind=cpu_bind,
                             mem_bind=mem_bind, labels=True)


def _execute(command, log_dir):
    with (Path(log_dir)/'cluster.out.log').open('w') as out, (Path(log_dir)/'cluster.err.log').open('w') as err:
        subprocess.run(command, stdout=out, stderr=err, check=True)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            digest.update(block)
    return digest.hexdigest()


def run_looppoint_cluster(*, simpoint_bin, bbv, output, workload, input_sha256, log_dir):
    """Launch SimPoint without NEMU_HOME. QEMU alone interprets the three files."""
    output = Path(output)
    if output.exists():
        raise FileExistsError(f'refusing to overwrite existing cluster results: {output}')
    bbv_sha, binary_sha = sha256(bbv), sha256(simpoint_bin)
    with TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        command = looppoint_command(simpoint_bin, bbv, work)
        (Path(log_dir)/'cluster.command.json').write_text(json.dumps(command, indent=2)+'\n')
        try:
            _execute(command, log_dir)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f'SimPoint failed ({exc.returncode}); inspect {log_dir}') from exc
        if sha256(bbv)!=bbv_sha or sha256(simpoint_bin)!=binary_sha:
            raise ValueError('SimPoint executable or BBV changed during clustering')
        outputs = {}
        for name in ('simpoints0', 'weights0', 'labels0'):
            path = work/name
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f'SimPoint did not produce {name}')
            outputs[name] = sha256(path)
        receipt = dict(status='SIMPOINT_FINISHED', workload=workload, input_sha256=input_sha256,
                       bbv_sha256=bbv_sha, binary_sha256=binary_sha, command=command, outputs=outputs)
        (work/'receipt.json').write_text(json.dumps(receipt, indent=2)+'\n')
        work.rename(output)


def run_cluster_step(*,
                     archive_root: str,
                     workload: str,
                     max_k: int | None = None,
                     cpu_bind: str = "0",
                     mem_bind: str = "0",
                     seedkm: int | None = None,
                     seedproj: int | None = None,
                     num_init_seeds: int = 2,
                     projection_dim: int | None = None,
                     exact_max_k: bool = False) -> None:
    nemu_paths = load_nemu_paths()
    output_dir = cluster_dir(archive_root, workload)
    os.makedirs(output_dir, exist_ok=True)
    log_dir = cluster_log_dir(archive_root, workload)
    os.makedirs(log_dir, exist_ok=True)
    command = build_cluster_command(
        simpoint_bin=nemu_paths.simpoint,
        archive_root=archive_root,
        workload=workload,
        cpu_bind=cpu_bind,
        mem_bind=mem_bind,
        max_k=max_k,
        seedkm=seedkm if seedkm is not None else random.randint(100000, 999999),
        seedproj=seedproj if seedproj is not None else random.randint(100000, 999999),
        num_init_seeds=num_init_seeds,
        projection_dim=projection_dim,
        exact_max_k=exact_max_k,
    )

    _execute(command, log_dir)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the clustering step")
    parser.add_argument("--archive-root", required=True)
    parser.add_argument("--workload", required=True)
    parser.add_argument("--max-k", type=int)
    parser.add_argument("--cpu-bind", default="0")
    parser.add_argument("--mem-bind", default="0")
    return parser


def main() -> int:
    args = build_arg_parser().parse_args()
    run_cluster_step(
        archive_root=args.archive_root,
        workload=args.workload,
        max_k=args.max_k,
        cpu_bind=args.cpu_bind,
        mem_bind=args.mem_bind,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
