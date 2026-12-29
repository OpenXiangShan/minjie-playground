import argparse
import json
import os
import subprocess
from pathlib import Path

from generate_checkpoint import DEFAULT_SEEDKM, DEFAULT_SEEDPROJ, add_seed_arguments
from generate_checkpoint import batch_path, sha256
from generate_checkpoint import cluster_dir
from generate_checkpoint import cluster_log_dir
from generate_checkpoint import load_nemu_paths
from generate_checkpoint import profiling_dir
from step_metadata import cluster_weight, write_json_file


def max_k_for_workload(workload: str, requested_max_k: int | None = None) -> int:
    default_max_k = 100 if workload == "xalancbmk" else 30
    if requested_max_k is None:
        return default_max_k
    return max(default_max_k, requested_max_k)


def build_cluster_command(*,
                          simpoint_bin: str,
                          archive_root: str,
                          workload: str,
                          cpu_bind: str,
                          mem_bind: str,
                          max_k: int | None,
                          seedkm: int,
                          seedproj: int) -> list[str]:
    output_dir = cluster_dir(archive_root, workload)
    return [
        "numactl",
        f"--cpunodebind={cpu_bind}",
        f"--membind={mem_bind}",
        simpoint_bin,
        "-loadFVFile",
        os.path.join(profiling_dir(archive_root, workload), "simpoint_bbv.gz"),
        "-saveSimpoints",
        os.path.join(output_dir, "simpoints0"),
        "-saveSimpointWeights",
        os.path.join(output_dir, "weights0"),
        "-inputVectorsGzipped",
        "-maxK",
        str(max_k_for_workload(workload, max_k)),
        "-numInitSeeds",
        "2",
        "-iters",
        "1000",
        "-seedkm",
        str(seedkm),
        "-seedproj",
        str(seedproj),
    ]


def cluster_record(archive_root, workload, max_k, seedkm, seedproj, source):
    output = Path(cluster_dir(archive_root, workload))
    profile = Path(profiling_dir(archive_root, workload))
    meta = profile / "simpoint_bbv_meta.tsv"
    return {
        "max_k": max_k_for_workload(workload, max_k),
        "seedkm": seedkm,
        "seedproj": seedproj,
        "source": source,
        "bbv_sha256": sha256(profile / "simpoint_bbv.gz"),
        "meta_sha256": sha256(meta) if meta.is_file() else None,
        "simpoints0_sha256": sha256(output / "simpoints0"),
        "weights0_sha256": sha256(output / "weights0"),
    }


def check_cluster(archive_root, workload, max_k, seedkm, seedproj, source):
    path = batch_path(archive_root, "cluster", workload, "cluster.json")
    if not path.is_file():
        raise ValueError(f"missing {path}, rerun from profiling in a fresh batch")
    saved = json.loads(path.read_text())
    # Standalone clustering has the profile but no firmware argument.
    current = cluster_record(archive_root, workload, max_k, seedkm, seedproj,
                             source if saved.get("source") else None)
    if saved != current:
        raise ValueError(f"cluster fingerprint mismatch for {workload}, use a new archive")


def run_cluster_step(*,
                     archive_root: str,
                     workload: str,
                     max_k: int | None = None,
                     seedkm: int = DEFAULT_SEEDKM,
                     seedproj: int = DEFAULT_SEEDPROJ,
                     source: dict | None = None,
                     cpu_bind: str = "0",
                     mem_bind: str = "0") -> None:
    nemu_paths = load_nemu_paths()
    output_dir = batch_path(archive_root, "cluster", workload)
    output_dir.mkdir(parents=True, exist_ok=True)
    log_dir = cluster_log_dir(archive_root, workload)
    os.makedirs(log_dir, exist_ok=True)
    command = build_cluster_command(
        simpoint_bin=nemu_paths.simpoint,
        archive_root=archive_root,
        workload=workload,
        cpu_bind=cpu_bind,
        mem_bind=mem_bind,
        max_k=max_k,
        seedkm=seedkm,
        seedproj=seedproj,
    )

    with open(os.path.join(log_dir, "cluster.out.log"), "w",
              encoding="utf-8") as out, open(
                  os.path.join(log_dir, "cluster.err.log"), "w",
                  encoding="utf-8") as err:
        subprocess.run(command, stdout=out, stderr=err, check=True)
    cluster_weight(output_dir.parent, workload)
    record = cluster_record(archive_root, workload, max_k, seedkm, seedproj, source)
    write_json_file(output_dir / "cluster.json", record)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the clustering step")
    parser.add_argument("--archive-root", required=True)
    parser.add_argument("--workload", required=True)
    parser.add_argument("--max-k", type=int)
    add_seed_arguments(parser)
    parser.add_argument("--cpu-bind", default="0")
    parser.add_argument("--mem-bind", default="0")
    return parser


def main() -> int:
    args = build_arg_parser().parse_args()
    run_cluster_step(
        archive_root=args.archive_root,
        workload=args.workload,
        max_k=args.max_k,
        seedkm=args.seedkm,
        seedproj=args.seedproj,
        cpu_bind=args.cpu_bind,
        mem_bind=args.mem_bind,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
