import argparse
import csv
import json
import os
import re
from decimal import Decimal
from itertools import product
from pathlib import Path

from generate_checkpoint import checkpoint_files
from generate_checkpoint import checkpoint_list_path
from generate_checkpoint import checkpoint_stage_name
from generate_checkpoint import cluster_stage_name
from generate_checkpoint import json_output_dir
from generate_checkpoint import profiling_stage_name


INSTRUCTION_REGEX = re.compile(r".*total guest instructions =\s*([0-9,]+)")
QEMU_PLUGIN_INSTRUCTION_REGEX = re.compile(
    r"From plugin, all exec (?:insn|instrs) (\d+)")


def profiling_instrs(profiling_log, spec_app, using_step_layout=False):
    new_path = os.path.join(profiling_log, spec_app, "profiling.out.log")
    new_err_path = os.path.join(profiling_log, spec_app, "profiling.err.log")
    old_path = os.path.join(profiling_log, f"{spec_app}-out.log")
    old_err_path = os.path.join(profiling_log, f"{spec_app}-err.log")

    if using_step_layout:
        if not os.path.exists(new_path):
            raise FileNotFoundError(new_path)
        paths = [new_path, new_err_path]
    elif os.path.exists(old_path):
        paths = [old_path, old_err_path]
    elif os.path.exists(new_path):
        paths = [new_path, new_err_path]
    else:
        raise FileNotFoundError(f"missing profiling log: {old_path} or {new_path}")

    base = 0
    qemu_plugin_instrs = None
    for path in paths:
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                start = re.search(r"Setting inst count base to Current inst count ([0-9,]+)", line)
                if start:
                    base = int(start[1].replace(",", ""))
                if "total guest instructions" in line:
                    match = INSTRUCTION_REGEX.findall(line)
                    if not match:
                        raise ValueError(
                            f"failed to parse instructions from {path}")
                    total = int(match[0].replace(",", ""))
                    if total < base:
                        raise ValueError(f"instruction count below profiling base in {path}")
                    return str(total - base)

                match = QEMU_PLUGIN_INSTRUCTION_REGEX.search(line)
                if match:
                    qemu_plugin_instrs = match.group(1)
    if qemu_plugin_instrs is not None:
        return qemu_plugin_instrs
    raise ValueError(f"failed to find instructions in {' or '.join(paths)}")


def cluster_weight(cluster_path, spec_app):
    points = {}
    ids = set()
    root = Path(cluster_path) / spec_app
    with (root / "simpoints0").open() as simpoints, (root / "weights0").open() as weights:
        for row, (point_line, weight_line) in enumerate(zip(simpoints, weights, strict=True), 1):
            point, cluster_id = point_line.split()
            weight, weight_id = weight_line.split()
            if (not point.isdecimal() or point in points or not cluster_id.isdecimal()
                    or cluster_id in ids or weight_id != cluster_id
                    or not 0 < float(weight) <= 1):
                raise ValueError(f"invalid SimPoint pair at {root}, row {row}")
            ids.add(cluster_id)
            points[point] = weight
    if not points:
        raise ValueError(f"empty SimPoint tables: {root}")

    return points


def build_workload_metadata(profiling_log, cluster_path, spec_app):
    return {
        "insts": profiling_instrs(profiling_log, spec_app),
        "points": cluster_weight(cluster_path, spec_app),
    }


def write_json_file(target_path, payload):
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=4) + "\n", encoding="utf-8")


def build_aggregated_json(json_result, coverage_limit=None):
    result = {}
    for workload, info in json_result.items():
        result[workload] = {
            "insts": info["insts"],
            "points": {},
        }
        cumulative_weight = 0.0
        sorted_points = sorted(info["points"].items(),
                               key=lambda item: float(item[1]),
                               reverse=True)
        for point, weight in sorted_points:
            result[workload]["points"][point] = weight
            cumulative_weight += float(weight)
            if coverage_limit is not None and cumulative_weight >= coverage_limit:
                break
    return result


def per_checkpoint_generate_json(result, target_dir):
    target_root = Path(target_dir)
    for spec, workload_metadata in result.items():
        write_json_file(target_root / f"{spec}.json", {spec: workload_metadata})

    write_json_file(target_root / "checkpoints_all.json",
                    build_aggregated_json(result))
    write_json_file(target_root / "checkpoints_cov0.3.json",
                    build_aggregated_json(result, coverage_limit=0.3))


def per_checkpoint_generate_worklist(cpt_path, target_path, json_result,
                                     profiling_path, interval):
    checkpoint_root = Path(cpt_path)
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    sample = Decimal(interval) / 1_000_000
    for workload, info in sorted(json_result.items()):
        workload_dir = checkpoint_root / workload
        meta = Path(profiling_path) / workload / "simpoint_bbv_meta.tsv"
        if meta.is_file():
            with meta.open() as stream:
                starts = {row["row"]: int(row["start0"])
                          for row in csv.DictReader(stream, delimiter="\t")
                          if row["row"] in info["points"] and int(row["interval"]) == interval}
            if starts.keys() != info["points"].keys():
                raise ValueError(f"missing or mismatched BBV positions in {meta}")
        else:
            starts = {point: int(point) * interval for point in info["points"]}
        for point in sorted(info["points"]):
            files = checkpoint_files(workload_dir / point)
            if not files or not files[0].stat().st_size:
                raise ValueError(f"missing or empty checkpoint for {workload}/{point}")
            warmup = Decimal(min(starts[point], interval)) / 1_000_000
            rows.append(f"{workload}_{point} {workload}/{point} 0 0 {warmup:f} {sample:f}\n")
    target.write_text("".join(rows), encoding="utf-8")


def generate_result_list(base_path, times, ids):
    result_list = []
    for profiling_id, cluster_id, checkpoint_id in product(
            range(ids[0], times[0]),
            range(ids[1], times[1]),
            range(ids[2], times[2]),
    ):
        cluster = cluster_stage_name(profiling_id, cluster_id)
        profiling = profiling_stage_name(profiling_id)
        checkpoint = checkpoint_stage_name(profiling_id, cluster_id,
                                           checkpoint_id)
        result_list.append({
            "cluster_path":
            os.path.join(base_path, cluster),
            "profiling_path": os.path.join(base_path, profiling),
            "profiling_log":
            os.path.join(base_path, "logs", profiling),
            "checkpoint_path":
            os.path.join(base_path, checkpoint),
            "json_dir":
            json_output_dir(base_path, checkpoint),
            "list_path":
            checkpoint_list_path(base_path, profiling_id, cluster_id,
                                 checkpoint_id),
        })
    return result_list


def generate_metadata(base_path, workloads, times, ids, interval=20_000_000):
    result_list = generate_result_list(base_path, times, ids)
    for result in result_list:
        json_result = {
            spec: build_workload_metadata(result["profiling_log"], result["cluster_path"], spec)
            for spec in workloads
        }
        per_checkpoint_generate_worklist(
            result["checkpoint_path"],
            result["list_path"],
            json_result,
            result["profiling_path"],
            interval,
        )
        per_checkpoint_generate_json(json_result, result["json_dir"])


def generate_checkpoint_metadata(archive_root, workloads, times, ids, interval):
    generate_metadata(
        base_path=archive_root,
        workloads=sorted(set(workloads)),
        times=times,
        ids=ids,
        interval=interval,
    )


def parse_csv_ints(value):
    return [int(item) for item in value.split(",")]


def build_arg_parser():
    parser = argparse.ArgumentParser(
        description="Generate checkpoint metadata and worklists",
    )
    parser.add_argument("--interval", type=int)
    parser.add_argument("--base-path", required=True, help="Checkpoint archive root")
    parser.add_argument("--workloads",
                        required=True,
                        help="Comma-separated workload names")
    parser.add_argument("--times",
                        default="1,1,1",
                        help="Comma-separated profiling,cluster,checkpoint counts")
    parser.add_argument("--ids",
                        default="0,0,0",
                        help="Comma-separated profiling,cluster,checkpoint start ids")
    return parser


def main():
    args = build_arg_parser().parse_args()
    workloads = [item for item in args.workloads.split(",") if item]
    # Standalone regeneration must use the same interval as capture.
    intervals = set()
    metadata = Path(args.base_path) / "metadata"
    for workload in workloads:
        for root in (metadata / "requests", metadata):
            request = root / f"{workload}.yaml"
            if request.is_file():
                for line in request.read_text().splitlines():
                    if line.startswith("interval: "):
                        intervals.add(int(line.split()[1]))
                break
    if args.interval is not None:
        intervals.add(args.interval)
    if len(intervals) > 1 or any(value <= 0 for value in intervals):
        raise ValueError("inconsistent or invalid checkpoint intervals")
    generate_metadata(
        base_path=args.base_path,
        workloads=workloads,
        times=parse_csv_ints(args.times),
        ids=parse_csv_ints(args.ids),
        interval=next(iter(intervals), 20_000_000),
    )


if __name__ == "__main__":
    main()
