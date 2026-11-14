import argparse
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
    output_dir = cluster_dir(archive_root, workload)
    command = [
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
        str(max_k_for_workload(workload, max_k, exact=exact_max_k)),
        "-numInitSeeds",
        str(num_init_seeds),
        "-iters",
        "1000",
        "-seedkm",
        str(seedkm),
        "-seedproj",
        str(seedproj),
    ]
    if projection_dim is not None:
        command.extend(["-dim", str(projection_dim)])
    return command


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

    with open(os.path.join(log_dir, "cluster.out.log"), "w",
              encoding="utf-8") as out, open(
                  os.path.join(log_dir, "cluster.err.log"), "w",
                  encoding="utf-8") as err:
        subprocess.run(command, stdout=out, stderr=err, check=True)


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
