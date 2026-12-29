import argparse
import json
import os
import re
from decimal import Decimal, InvalidOperation
from itertools import product
from pathlib import Path

from generate_checkpoint import batch_path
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

    qemu_plugin_instrs = None
    for path in paths:
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                if "total guest instructions" in line:
                    match = INSTRUCTION_REGEX.findall(line)
                    if not match:
                        raise ValueError(
                            f"failed to parse instructions from {path}")
                    return match[0].replace(",", "")

                match = QEMU_PLUGIN_INSTRUCTION_REGEX.search(line)
                if match:
                    qemu_plugin_instrs = match.group(1)
    if qemu_plugin_instrs is not None:
        return qemu_plugin_instrs
    raise ValueError(f"failed to find instructions in {' or '.join(paths)}")


def cluster_weight(cluster_path, spec_app):
    """Join by cluster ID. Keep every nonempty cluster, including tiny weights."""
    directory = batch_path(cluster_path, spec_app)

    def rows(name):
        path = batch_path(directory, name)
        result = {}
        for line in path.read_text().splitlines():
            value, cid = line.split()
            if not cid.isdecimal() or int(cid) in result:
                raise ValueError(f"invalid or duplicate cluster ID in {path}: {cid}")
            result[int(cid)] = value
        return result

    points, weights = rows("simpoints0"), rows("weights0")
    if not points or points.keys() != weights.keys():
        raise ValueError(f"empty or unmatched cluster IDs in {directory}")
    joined = {point: weights[cid] for cid, point in points.items()}
    if len(joined) != len(points):
        raise ValueError(f"duplicate SimPoint in {directory}")
    validate_points(joined)
    return joined


def validate_points(points):
    try:
        weights = {p: Decimal(str(w)) for p, w in points.items()}
    except InvalidOperation as error:
        raise ValueError("invalid point weight") from error
    if any(not p.isdecimal() or str(int(p)) != p or not w.is_finite() or
           not 0 < w <= 1 for p, w in weights.items()):
        raise ValueError("invalid point ID or weight")
    if abs(sum(weights.values()) - 1) > Decimal("0.00001"):
        raise ValueError("full point weights must sum to one")
    return weights


def select_points(points, coverage_limit=None):
    """Take the shortest descending prefix, preserving input order for ties."""
    weights = validate_points(points)
    limit = Decimal(str(coverage_limit)) if coverage_limit is not None else None
    selected = {}
    total = Decimal(0)
    for point in sorted(weights, key=weights.get, reverse=True):
        selected[point] = points[point]
        total += weights[point]
        if limit is not None and total >= limit:
            break
    return selected, float(total)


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
        selected, total = select_points(info["points"], coverage_limit)
        result[workload] = {**info, "points": selected, "raw_weight_sum": total}
    return result


def per_checkpoint_generate_json(profiling_log, cluster_path, app_list, target_dir):
    result = {}
    target_root = Path(target_dir)
    target_root.mkdir(parents=True, exist_ok=True)

    for spec in app_list:
        workload_metadata = build_workload_metadata(profiling_log, cluster_path,
                                                    spec)
        result[spec] = workload_metadata
        write_json_file(target_root / f"{spec}.json", {spec: workload_metadata})

    write_json_file(target_root / "checkpoints_all.json",
                    build_aggregated_json(result))
    write_json_file(target_root / "checkpoints_cov0.3.json",
                    build_aggregated_json(result, coverage_limit=0.3))
    return result


def per_checkpoint_generate_worklist(cpt_path, target_path, json_result):
    checkpoint_root = Path(cpt_path)
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not checkpoint_root.exists():
        target.write_text("", encoding="utf-8")
        return

    with target.open("w", encoding="utf-8") as handle:
        for workload_dir in sorted(entry for entry in checkpoint_root.iterdir()
                                   if entry.is_dir()):
            for checkpoint_dir in sorted(entry
                                         for entry in workload_dir.iterdir()
                                         if entry.is_dir()):
                workload = workload_dir.name
                point = checkpoint_dir.name
                if workload not in json_result or point not in json_result[workload]["points"]:
                    continue
                rel_path = checkpoint_dir.relative_to(checkpoint_root).as_posix()
                name = f"{workload}_{point}"
                print(f"{name} {rel_path} 0 0 20 20", file=handle)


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


def generate_metadata(base_path, workloads, times, ids):
    result_list = generate_result_list(base_path, times, ids)
    for result in result_list:
        json_result = per_checkpoint_generate_json(
            result["profiling_log"],
            result["cluster_path"],
            workloads,
            result["json_dir"],
        )
        per_checkpoint_generate_worklist(
            result["checkpoint_path"],
            result["list_path"],
            json_result,
        )


def generate_checkpoint_metadata(archive_root, workloads, times, ids):
    generate_metadata(
        base_path=archive_root,
        workloads=sorted(set(workloads)),
        times=times,
        ids=ids,
    )


def parse_csv_ints(value):
    return [int(item) for item in value.split(",")]


def build_arg_parser():
    parser = argparse.ArgumentParser(
        description="Generate checkpoint metadata and worklists",
    )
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
    generate_metadata(
        base_path=args.base_path,
        workloads=workloads,
        times=parse_csv_ints(args.times),
        ids=parse_csv_ints(args.ids),
    )


if __name__ == "__main__":
    main()
