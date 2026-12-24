import argparse
import os
import subprocess
from pathlib import Path

from generate_checkpoint import COMPRESSED_CHECKPOINT_SUFFIXES
from generate_checkpoint import checkpoint_dir
from generate_checkpoint import checkpoint_files
from generate_checkpoint import checkpoint_log_dir
from generate_checkpoint import checkpoint_stage_name
from generate_checkpoint import cluster_stage_name
from generate_checkpoint import load_nemu_paths
from generate_checkpoint import load_qemu_paths
from generate_checkpoint import profiling_dir
from generate_checkpoint import QEMU_CPU
from generate_checkpoint import resolve_qemu_memory
from generate_checkpoint import validate_stage_logs
from generate_checkpoint import validate_workload
from step_metadata import cluster_weight
from step_metadata import read_cluster_points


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
                             simpoint_root: str | None = None) -> list[str]:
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
        simpoint_root or os.path.join(archive_root, cluster_stage_name()),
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
                                  simpoint_root: str | None = None) -> list[str]:
    machine = (
        f"nemu,simpoint-path={simpoint_root or os.path.join(archive_root, cluster_stage_name())},"
        f"workload={workload},"
        f"cpt-interval={interval},"
        f"output-base-dir={archive_root},"
        f"config-name={checkpoint_stage_name()},"
        "checkpoint-mode=SimpointCheckpoint")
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


def checkpoint_point_has_artifact(point_dir: str, copies: int = 1,
                                  memory_bytes: int | None = None) -> bool:
    files = checkpoint_files(Path(point_dir))
    if not files:
        return False
    path = files[0]
    with path.open("rb") as stream:
        magic = stream.read(4)
    if magic == b"\x28\xb5\x2f\xfd":
        decoder = "zstd"
    elif path.suffix == ".gz" and magic.startswith(b"\x1f\x8b"):
        decoder = "gzip"
    else:
        return False

    # Read to EOF even after the last slot. Only the decoder can verify the tail.
    total = 0
    slots = 0
    with subprocess.Popen([decoder, "-qdc", "--", str(path)], stdout=subprocess.PIPE) as proc:
        while chunk := proc.stdout.read(1 << 20):
            # QEMU stores one 1 MiB slot per hart starting at 3 MiB.
            if copies > 1 and 3 <= total >> 20 < 3 + copies:
                if int.from_bytes(chunk[0xf5ff8:0xf6000], "little") == copies:
                    slots += 1
            total += len(chunk)
        return (proc.wait() == 0 and total > 0 and (copies == 1 or slots == copies)
                and (memory_bytes is None or total == memory_bytes))


def checkpoint_memory_bytes(memory: str | None) -> int | None:
    if not memory:
        return None
    units = {"K": 10, "M": 20, "G": 30, "T": 40}
    suffix = memory[-1].upper()
    if suffix in units:
        return int(memory[:-1]) << units[suffix]
    return int(memory) << 20  # QEMU -m defaults to MiB.


def count_checkpoints(archive_root: str, workload: str) -> int:
    root = Path(checkpoint_dir(archive_root, workload))
    points = cluster_weight(os.path.join(archive_root, cluster_stage_name()), workload)
    return sum(len(checkpoint_files(root / point)) for point in points)


def inspect_checkpoints(archive_root: str, workload: str, copies: int,
                        qemu_memory: str | None) -> tuple[list[str], list[str]]:
    expected, all_points = read_cluster_points(
        os.path.join(archive_root, cluster_stage_name()), workload)
    root = Path(checkpoint_dir(archive_root, workload))
    if root.exists():
        extra = {p.name for p in root.iterdir()
                 if p.is_dir() or p.suffix in COMPRESSED_CHECKPOINT_SUFFIXES} - all_points
        if extra:
            raise ValueError(f"unexpected checkpoint points: {sorted(extra)}")
    memory_bytes = checkpoint_memory_bytes(qemu_memory) if copies > 1 else None
    present, missing = [], []
    for point in expected:
        valid = checkpoint_point_has_artifact(root / point, copies, memory_bytes)
        (present if valid else missing).append(point)
    return present, missing


def validate_outputs(archive_root: str, workload: str, copies: int = 1,
                     qemu_memory: str | None = None) -> None:
    from step_profiling import validate_bbv

    validate_bbv(Path(profiling_dir(archive_root, workload)) / "simpoint_bbv.gz")
    _, missing = inspect_checkpoints(archive_root, workload, copies, qemu_memory)
    if missing:
        raise ValueError(f"missing or invalid checkpoints for {workload}: {missing}")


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
                        cpu_bind: str = "0",
                        mem_bind: str = "0",
                        simpoint_root: str | None = None) -> int:
    read_cluster_points(os.path.join(archive_root, cluster_stage_name()), workload)
    os.makedirs(checkpoint_dir(archive_root, workload), exist_ok=True)
    log_dir = checkpoint_log_dir(archive_root, workload)
    os.makedirs(log_dir, exist_ok=True)
    if copies > 1:
        qemu_paths = load_qemu_paths()
        qemu_memory = resolve_qemu_memory(workload_bin, qemu_memory)
        command = build_qemu_checkpoint_command(
            qemu_bin=qemu_paths.qemu,
            workload_bin=workload_bin,
            archive_root=archive_root,
            workload=workload,
            interval=interval,
            simpoint_root=simpoint_root,
            copies=copies,
            qemu_memory=qemu_memory,
        )
    else:
        nemu_paths = load_nemu_paths()
        command = build_checkpoint_command(
            nemu_bin=nemu_paths.nemu,
            workload_bin=workload_bin,
            archive_root=archive_root,
            workload=workload,
            interval=interval,
            simpoint_root=simpoint_root,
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
    if proc.returncode == 0:
        validate_stage_logs(log_dir, "checkpoint", copies)
        validate_outputs(archive_root, workload, copies, qemu_memory)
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
    validate_workload(args.workload_bin, args.copies)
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
