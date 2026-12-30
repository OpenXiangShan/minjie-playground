import argparse
import os
import struct
import subprocess
import tempfile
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
                             simpoint_root: str | None = None,
                             output_root: str | None = None) -> list[str]:
    return [
        "numactl",
        f"--cpunodebind={cpu_bind}",
        f"--membind={mem_bind}",
        nemu_bin,
        workload_bin,
        "-D",
        output_root or archive_root,
        "-w",
        workload,
        "-C",
        checkpoint_stage_name(),
        "-b",
        "-S",
        simpoint_root or os.path.join(archive_root, cluster_stage_name()),
        "--cpt-interval",
        str(interval),
        "--warmup-interval",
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
                                  simpoint_root: str | None = None,
                                  output_root: str | None = None) -> list[str]:
    machine = (
        f"nemu,simpoint-path={simpoint_root or os.path.join(archive_root, cluster_stage_name())},"
        f"workload={workload},"
        f"cpt-interval={interval},warmup-interval={interval},"
        f"output-base-dir={output_root or archive_root},"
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
    first_slot = 0 if copies == 1 else 3
    with subprocess.Popen([decoder, "-qdc", "--", str(path)], stdout=subprocess.PIPE) as proc:
        while chunk := proc.stdout.read(1 << 20):
            # Single-hart state starts at zero, QEMU slots start at 3 MiB.
            if first_slot <= total >> 20 < first_slot + copies and len(chunk) == 1 << 20:
                magic, pc, mode = struct.unpack_from("<QQQ", chunk, 0xecdb0)
                harts = struct.unpack_from("<Q", chunk, 0xf5ff8)[0]
                if (magic == 0xbeef and pc and pc % 2 == 0 and mode in (0, 1, 3)
                        and (copies == 1 or harts == copies)):
                    slots += 1
                    # The checkpoint cannot replay pending external interrupts.
                    mip = struct.unpack_from("<Q", chunk, 0xedff0 + 8 * 0x344)[0]
                    if mip & ((1 << 11) | (1 << 9)):
                        raise ValueError(f"pending external interrupt in {path}")
            total += len(chunk)
        return (proc.wait() == 0 and slots == copies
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
                        qemu_memory: str | None, simpoint_root: str | None = None
                        ) -> tuple[list[str], list[str]]:
    expected = cluster_weight(
        simpoint_root or os.path.join(archive_root, cluster_stage_name()), workload)
    root = Path(checkpoint_dir(archive_root, workload))
    if root.exists():
        extra = {p.name for p in root.iterdir()
                 if p.is_dir() or p.suffix in COMPRESSED_CHECKPOINT_SUFFIXES} - expected.keys()
        if extra:
            raise ValueError(f"unexpected checkpoint points: {sorted(extra)}")
    memory_bytes = checkpoint_memory_bytes(qemu_memory) if copies > 1 else None
    present, missing = [], []
    for point in expected:
        valid = checkpoint_point_has_artifact(root / point, copies, memory_bytes)
        (present if valid else missing).append(point)
    return present, missing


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
    from step_profiling import validate_bbv

    simpoint_root = simpoint_root or os.path.join(archive_root, cluster_stage_name())
    cluster_weight(simpoint_root, workload)
    validate_bbv(Path(profiling_dir(archive_root, workload)) / "simpoint_bbv.gz")
    os.makedirs(checkpoint_dir(archive_root, workload), exist_ok=True)
    log_dir = checkpoint_log_dir(archive_root, workload)
    os.makedirs(log_dir, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=archive_root) as staging:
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
                output_root=staging,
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
                output_root=staging,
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
        if proc.returncode:
            return proc.returncode
        validate_stage_logs(log_dir, "checkpoint", copies)
        present, missing = inspect_checkpoints(staging, workload, copies, qemu_memory, simpoint_root)
        if missing:
            raise ValueError(f"missing or invalid checkpoints for {workload}: {missing}")

        # Publish only fully decoded files. A retry never touches other points.
        for point in present:
            source, = checkpoint_files(Path(checkpoint_dir(staging, workload)) / point)
            directory = Path(checkpoint_dir(archive_root, workload)) / point
            directory.mkdir(exist_ok=True)
            previous = checkpoint_files(directory)
            target = directory / source.name
            os.replace(source, target)
            if previous and previous[0] != target:
                previous[0].unlink()
    return 0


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
