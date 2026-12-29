import argparse
import os
import subprocess
from pathlib import Path

from generate_checkpoint import batch_path
from generate_checkpoint import checkpoint_dir
from generate_checkpoint import checkpoint_log_dir
from generate_checkpoint import checkpoint_stage_name
from generate_checkpoint import cluster_dir
from generate_checkpoint import load_nemu_paths
from generate_checkpoint import load_qemu_paths
from generate_checkpoint import profiling_dir
from generate_checkpoint import QEMU_CPU
from generate_checkpoint import resolve_qemu_memory
from step_metadata import cluster_weight


COMPRESSED_CHECKPOINT_SUFFIXES = (".gz", ".zstd")
CHECKPOINT_FORMAT = "zstd"
PROCESS_TERMINATE_TIMEOUT_SECONDS = 10


def build_checkpoint_command(*,
                             nemu_bin: str,
                             workload_bin: str,
                             archive_root: str,
                             workload: str,
                             interval: int,
                             cpu_bind: str,
                             mem_bind: str,
                             simpoint_path: str) -> list[str]:
    return [
        "numactl",
        f"--cpunodebind={cpu_bind}",
        f"--membind={mem_bind}",
        nemu_bin,
        workload_bin,
        "-D",
        archive_root,
        "-w",
        workload,
        "-C",
        checkpoint_stage_name(),
        "-b",
        "-S",
        simpoint_path,
        "--cpt-interval",
        str(interval),
        "--checkpoint-format",
        CHECKPOINT_FORMAT,
    ]


def build_qemu_checkpoint_command(*,
                                  qemu_bin: str,
                                  workload_bin: str,
                                  archive_root: str,
                                  workload: str,
                                  interval: int,
                                  copies: int,
                                  qemu_memory: str,
                                  simpoint_path: str) -> list[str]:
    machine = (
        f"nemu,simpoint-path={simpoint_path},"
        f"workload={workload},"
        f"cpt-interval={interval},"
        f"output-base-dir={archive_root},"
        f"config-name={checkpoint_stage_name()},"
        "checkpoint-mode=SimpointCheckpoint")
    meta = Path(profiling_dir(archive_root, workload)) / "simpoint_bbv_meta.tsv"
    if meta.is_file():
        machine += f",bbv-meta={meta}"
    return [
        qemu_bin,
        "-bios",
        workload_bin,
        "-M",
        machine,
        "-nographic",
        "-m",
        qemu_memory,
        "-smp",
        str(copies),
        "-cpu",
        QEMU_CPU,
    ]


def missing_checkpoints(archive_root, workload):
    points = cluster_weight(Path(archive_root) / "cluster", workload)
    missing = []
    for point in points:
        directory = batch_path(archive_root, checkpoint_stage_name(), workload, point)
        files = [p for p in directory.glob(f"_{point}_*")
                 if p.suffix in COMPRESSED_CHECKPOINT_SUFFIXES]
        if any(p.is_symlink() for p in files):
            raise ValueError(f"linked checkpoint in {directory}")
        if not files or not all(p.is_file() and p.stat().st_size for p in files):
            missing.append(point)
    return missing


def count_checkpoints(archive_root: str, workload: str) -> int:
    workload_checkpoint_dir = checkpoint_dir(archive_root, workload)
    return sum(
        1 for root, _, files in os.walk(workload_checkpoint_dir)
        for name in files if name.endswith(COMPRESSED_CHECKPOINT_SUFFIXES))


def validate_outputs(archive_root: str, workload: str) -> None:
    required = [
        os.path.join(profiling_dir(archive_root, workload), "simpoint_bbv.gz"),
        os.path.join(cluster_dir(archive_root, workload), "simpoints0"),
        os.path.join(cluster_dir(archive_root, workload), "weights0"),
    ]
    for path in required:
        if not os.path.exists(path):
            raise FileNotFoundError(f"expected output missing: {path}")

    missing_points = missing_checkpoints(archive_root, workload)
    if missing_points:
        raise FileNotFoundError(
            "missing compressed checkpoint artifacts for expected simpoints: "
            + ", ".join(missing_points))


def terminate_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=PROCESS_TERMINATE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def run_checkpoint_step(*,
                        archive_root: str,
                        workload: str,
                        workload_bin: str,
                        interval: int,
                        copies: int = 1,
                        qemu_memory: str | None = None,
                        missing_points: list[str] | None = None,
                        cpu_bind: str = "0",
                        mem_bind: str = "0") -> int:
    batch_path(archive_root, checkpoint_stage_name(), workload).mkdir(parents=True, exist_ok=True)
    log_dir = checkpoint_log_dir(archive_root, workload)
    os.makedirs(log_dir, exist_ok=True)
    # QEMU reads the two tables in lockstep. Stage the ID join without
    # overwriting the full cluster tables during partial resume.
    points = cluster_weight(Path(archive_root) / "cluster", workload)
    selected = points if missing_points is None else missing_points
    aligned = Path(log_dir) / "cluster" / workload
    aligned.mkdir(parents=True, exist_ok=True)
    with (
        (aligned / "simpoints0").open("w") as simpoints,
        (aligned / "weights0").open("w") as weights,
    ):
        for cid, point in enumerate(selected):
            print(point, cid, file=simpoints)
            print(points[point], cid, file=weights)

    if copies > 1:
        qemu_paths = load_qemu_paths()
        command = build_qemu_checkpoint_command(
            qemu_bin=qemu_paths.qemu,
            workload_bin=workload_bin,
            simpoint_path=str(aligned.parent),
            archive_root=archive_root,
            workload=workload,
            interval=interval,
            copies=copies,
            qemu_memory=resolve_qemu_memory(workload_bin, qemu_memory),
        )
    else:
        nemu_paths = load_nemu_paths()
        command = build_checkpoint_command(
            nemu_bin=nemu_paths.nemu,
            workload_bin=workload_bin,
            simpoint_path=str(aligned.parent),
            archive_root=archive_root,
            workload=workload,
            interval=interval,
            cpu_bind=cpu_bind,
            mem_bind=mem_bind,
        )

    with open(os.path.join(log_dir, "checkpoint.out.log"), "w",
              encoding="utf-8") as out, open(
                  os.path.join(log_dir, "checkpoint.err.log"), "w",
                  encoding="utf-8") as err:
        proc = subprocess.Popen(command, stdout=out, stderr=err)
        try:
            proc.wait()
        except BaseException:
            terminate_process(proc)
            raise
    return proc.returncode


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the checkpoint step")
    parser.add_argument("--archive-root", required=True)
    parser.add_argument("--workload", required=True)
    parser.add_argument("--workload-bin", required=True)
    parser.add_argument("--interval", type=int, default=20_000_000)
    parser.add_argument("--copies", type=int, default=1)
    parser.add_argument("--qemu-memory")
    parser.add_argument("--cpu-bind", default="0")
    parser.add_argument("--mem-bind", default="0")
    return parser


def main() -> int:
    args = build_arg_parser().parse_args()
    return run_checkpoint_step(
        archive_root=args.archive_root,
        workload=args.workload,
        workload_bin=args.workload_bin,
        interval=args.interval,
        copies=args.copies,
        qemu_memory=args.qemu_memory,
        cpu_bind=args.cpu_bind,
        mem_bind=args.mem_bind,
    )


if __name__ == "__main__":
    raise SystemExit(main())
