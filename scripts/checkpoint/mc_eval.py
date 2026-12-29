"""Score complete sets of XiangShan SMT checkpoint windows."""

import argparse
import configparser
import hashlib
import json
import math
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from generate_checkpoint import batch_path
from step_metadata import select_points, write_json_file


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def weights(root):
    directory = root / "json"
    full = json.loads((directory / "checkpoints_all.json").read_text())
    cov = json.loads((directory / "checkpoints_cov0.3.json").read_text())
    require(full.keys() == cov.keys(), "different workload sets")
    scopes = {}
    for name, info in full.items():
        scopes[name] = {}
        for label, limit, manifest in (("full", None, info), ("cov0.3", 0.3, cov[name])):
            points, total = select_points(info["points"], limit)
            require(points == manifest["points"] and info["insts"] == manifest["insts"]
                    and total == manifest.get("raw_weight_sum", total),
                    f"{name}: inconsistent {label} manifest")
            scopes[name][label] = {p: float(w) for p, w in points.items()}
    return scopes


def log_lines(directory):
    path = directory / "run.log"
    if path.is_file():
        with path.open(errors="replace") as log:
            yield from log
    else:
        with subprocess.Popen(["zstd", "-qdc", directory / "run.log.zst"],
                              stdout=subprocess.PIPE, text=True, errors="replace") as proc:
            yield from proc.stdout
            require(proc.wait() == 0, "cannot decompress run.log.zst")


def check_log(directory, checkpoint, legacy):
    failure = re.compile(r"SIGILL|unhandled signal 4\b|illegal instruction|panic:|fatal:|"
                         r"bad trap|difftest[: ]+(?:fail|mismatch)|register mismatch", re.I)
    restored = stopped = warning = False
    for line in log_lines(directory):
        if match := failure.search(line):
            raise ValueError(match[0])
        if "Unserializing physical memory from file " in line:
            require(line.rstrip().endswith(" " + checkpoint), "wrong restored checkpoint")
            restored = True
        if "a thread reached the max instruction count" in line:
            stopped = True
        if "warn: mip:" in line:
            warning = True
    require(restored and stopped == legacy, "missing restore or unexpected stop")
    return warning


def window(block, harts, period):
    fields = (r"^(simTicks|finalTick|system\.cpu_clk_domain\.clock|"
              r"system\.cpu\.(?:numCycles|committedInsts::\w+))\s+(\d+)")
    values = {k: int(v) for k, v in re.findall(fields, block, re.M)}
    ticks, end = values["simTicks"], values["finalTick"]
    cycles = values["system.cpu.numCycles"]
    start = end - ticks
    # gem5 may count the initial clock edge in the first dump.
    require(period == values["system.cpu_clk_domain.clock"] and ticks > 0 and
            ticks % period == 0 and cycles - ticks // period in ((0, 1) if start == 0 else (0,)),
            "tick/cycle mismatch")
    prefix = "system.cpu.committedInsts::"
    counts = [values[prefix + str(i)] for i in range(harts)]
    total = sum(counts)
    require(min(counts) > 0 and total == values[prefix + "total"], "idle hart or bad total")
    rows = [dict(hart=i, commitInstr=n, IPC=n / cycles, CPI=cycles / n)
            for i, n in enumerate(counts)]
    return dict(start_tick=start, end_tick=end, global_cycles=cycles, harts=rows,
                agg_IPC=total / cycles, agg_CPI=cycles / total,
                imbalance=1 - min(counts) / max(counts))


def extract(plan, item, root):
    directory = Path(item["directory"])
    harts = plan["harts"]
    point, name = str(item["point"]), item["workload"]
    legacy = item["window"] == "any"
    row = dict(cohort=item["cohort"], workload=name, point=point, window=item["window"],
               directory=str(directory), roi=None)
    try:
        result = json.loads((directory / "result.json").read_text())
        require(result["rc"] == 0, f"exit code {result['rc']}")
        config = (directory / "config.ini").read_text()
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.optionxform = str
        cfg.read_string(config)
        system, cpu = cfg["system"], cfg["system.cpu"]
        devices = ("system.hartctrl", "system.lint")
        require(system.getint("num_cpus") == 1 and cpu.getint("numThreads") == harts and
                all(cfg[k].getint("num_threads") == harts for k in devices),
                "hart count mismatch")
        checkpoint = Path(system["gcpt_file"])
        require(system.getboolean("restore_from_gcpt") and
                checkpoint.parent.resolve() == batch_path(root, "checkpoint", name, point) and
                checkpoint.is_file() and not checkpoint.is_symlink() and
                checkpoint.name.startswith(f"_{point}_"), "wrong checkpoint batch or point")
        warning = check_log(directory, str(checkpoint), legacy)
        period = cfg[cpu["clk_domain"]].getint("clock")
        stats = (directory / "stats.txt").read_text()
        blocks = stats.split("Begin Simulation Statistics")[1:]
        require(len(blocks) in (1, 2) and
                all(b.count("End Simulation Statistics") == 1 for b in blocks), "incomplete stats")
        dumps = [window(b, harts, period) for b in blocks]
        first, last = dumps[0], dumps[-1]
        require(first["start_tick"] == 0 and
                (len(dumps) == 1 or first["end_tick"] == last["start_tick"]), "bad reset")
        target = item["target"]
        cap = cpu.getint("max_insts_any_thread")
        warmup = cpu.getint("warmupInstCount")
        if legacy:
            peak = max(sum(d["harts"][i]["commitInstr"] for d in dumps) for i in range(harts))
            require(cap == target and 0 <= peak - target < 2 * cpu.getint("commitWidth"),
                    "cumulative instruction limit missed")
            if len(dumps) == 2:
                require(0 < warmup <= max(h["commitInstr"] for h in first["harts"]) < cap,
                        "bad instruction warmup")
        else:
            require(len(dumps) == 2 and cap == warmup == 0 and
                    first["end_tick"] == item["warmup_cycles"] * period and
                    last["global_cycles"] == target, "cycle window missed")
        row["warmup"] = first
        if len(dumps) == 1:
            row["status"] = "smoke"
        else:
            row["roi"] = last
            model = re.sub(r"^gcpt_file=.*$", "", config, flags=re.M)
            row["config_sha256"] = hashlib.sha256(model.encode()).hexdigest()
            if warning or last["imbalance"] > plan.get("imbalance_limit", 0.5):
                row.update(status="quarantine",
                           reason="restore warning" if warning else "progress skew")
            else:
                row["status"] = "eligible"
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, configparser.Error) as exc:
        row.update(status="invalid", reason=str(exc))
    return row


def scores(records, scopes):
    groups = defaultdict(dict)
    for row in records:
        group = groups[row["cohort"], row["window"], row["workload"]]
        require(row["point"] not in group, "duplicate run")
        group[row["point"]] = row
    results = []
    for (cohort, mode, name), group in groups.items():
        good = {p: r["roi"] for p, r in group.items() if r["status"] == "eligible"}
        for label, points in scopes[name].items():
            total = math.fsum(points.values())
            missing = sorted(points.keys() - good.keys())
            row = dict(cohort=cohort, window=mode, workload=name, scope=label,
                       raw_sum=total, missing_or_excluded=missing)
            if not missing:
                for metric in ("agg_IPC", "agg_CPI"):
                    row[metric] = math.fsum(w * good[p][metric] for p, w in points.items()) / total
            results.append(row)
    return results


def evaluate(plan, out):
    root = Path(plan["archive"]).resolve()
    require(plan["harts"] in (2, 4), "expected SMT2 or SMT4")
    require(0 <= plan.get("imbalance_limit", 0.5) <= 1, "invalid imbalance limit")
    scopes = weights(root)
    records, settings = [], {}
    for item in plan["runs"]:
        key = item["cohort"], item["window"], item["workload"]
        require(item["window"] in ("cycle_aligned", "any") and item["target"] > 0,
                "invalid window or target")
        require(str(item["point"]) in scopes[item["workload"]]["full"], "unknown point")
        row = extract(plan, item, root)
        if row["status"] == "eligible":
            policy = item["target"], item.get("warmup_cycles"), row["config_sha256"]
            require(settings.setdefault(key, policy) == policy, "mixed window settings")
        records.append(row)
    write_json_file(out / "scores.json", scores(records, scopes))
    for status in ("eligible", "quarantine", "smoke", "invalid"):
        write_json_file(out / f"{status}.json", [r for r in records if r["status"] == status])
    print(json.dumps(Counter(r["status"] for r in records)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    evaluate(json.loads(args.plan.read_text()), args.out)
