"""LoopPoint profiling, metadata and marker-triggered GCPT stages."""
import argparse
import json
from pathlib import Path
import subprocess

from generate_checkpoint import (
    QEMU_CPU,
    checkpoint_log_dir,
    checkpoint_stage_name,
    load_qemu_paths,
    profiling_dir,
    profiling_log_dir,
    resolve_qemu_memory,
)
from looppoint_metadata import (build_profile_report,
                                filter_spin_loop_features,
                                select_stable_worker_loops,
                                validate_loop_replay,
                                validate_complete_profile, write_metadata,
                                write_simpoint_bbv)


def _range(value: str, name: str) -> tuple[int, int]:
    try:
        a, b = (int(x, 0) for x in value.split(":", 1))
    except Exception as exc:
        raise ValueError(f"{name} must be BEGIN:END") from exc
    if a < 0 or b <= a:
        raise ValueError(f"{name} must be a non-empty increasing range")
    return a, b


def build_profile_command(*, qemu_bin, plugin, workload_bin, workload,
                          target_dir, interval, copies, qemu_memory,
                          app_range, marker_range, excludes=(),
                          loop_marker_file=None, excluded_work_pcs_file=None):
    if copies != 2:
        raise ValueError("the first LoopPoint implementation supports exactly two harts")
    app_begin, app_end = _range(app_range, "app range")
    marker_begin, marker_end = _range(marker_range, "marker range")
    if marker_begin < app_begin or marker_end > app_end:
        raise ValueError("marker range must be contained in app range")
    if not Path(plugin).is_file():
        raise FileNotFoundError(plugin)
    plugin_args = [f"target={target_dir}", f"workload={workload}",
                   f"interval={interval}", "harts=2",
                   f"app-begin={app_begin:#x}", f"app-end={app_end:#x}",
                   f"marker-begin={marker_begin:#x}", f"marker-end={marker_end:#x}"]
    for value in excludes:
        begin, end = _range(value, "exclude range")
        if begin < app_begin or end > app_end:
            raise ValueError("excluded ranges must be inside app range")
        plugin_args.append(f"exclude={begin:#x}:{end:#x}")
    if loop_marker_file is not None:
        if not Path(loop_marker_file).is_file():
            raise FileNotFoundError(loop_marker_file)
        plugin_args.append(f"loop-markers={loop_marker_file}")
    if excluded_work_pcs_file is not None:
        if not Path(excluded_work_pcs_file).is_file():
            raise FileNotFoundError(excluded_work_pcs_file)
        plugin_args.append(f"exclude-work-pcs={excluded_work_pcs_file}")
    plugin_spec = f"{plugin}," + ",".join(plugin_args)
    return [qemu_bin, "-bios", workload_bin, "-M", "nemu", "-nographic",
            "-m", qemu_memory, "-smp", "2", "-cpu", QEMU_CPU,
            "-plugin", plugin_spec]


def build_checkpoint_command(*, qemu_bin, workload_bin, workload,
                             archive_root, target_file, copies, qemu_memory):
    if copies != 2:
        raise ValueError("the first LoopPoint implementation supports exactly two harts")
    if not Path(target_file).is_file():
        raise FileNotFoundError(target_file)
    config = (f"nemu,workload={workload},output-base-dir={archive_root},"
              f"config-name={checkpoint_stage_name()},"
              "checkpoint-mode=LoopPointCheckpoint,"
              f"looppoint-targets={target_file}")
    return [qemu_bin, "-bios", workload_bin, "-M", config, "-nographic",
            "-m", qemu_memory, "-smp", "2", "-cpu", QEMU_CPU]


def run_logged(command: list[str], out_log: Path, err_log: Path) -> int:
    out_log.parent.mkdir(parents=True, exist_ok=True)
    with out_log.open("w", encoding="utf-8") as out, err_log.open(
            "w", encoding="utf-8") as err:
        return subprocess.run(command, stdout=out, stderr=err, check=False).returncode


def validate_guest_completion(out_log: str | Path) -> None:
    output = Path(out_log).read_text(encoding="utf-8", errors="replace")
    if "HIT GOOD TRAP" not in output.upper():
        raise ValueError(
            f"LoopPoint guest did not report HIT GOOD TRAP; inspect {out_log}")


def validate_marker_snapshot(sidecar_path: str | Path, marker: dict) -> None:
    """Require the GCPT to be saved immediately before the profiled marker."""
    sidecar_path = Path(sidecar_path)
    snapshot = json.loads(sidecar_path.read_text(encoding="utf-8"))
    key = marker.get("branch_pc", marker["pc"])
    counts = snapshot.get("pc_counts", {})
    expected = int(marker.get("branch_count", marker["count"]))
    if marker.get("kind", "pc") != "taken":
        expected -= 1
    actual = counts.get(key)
    if actual != expected:
        raise ValueError(
            f"marker snapshot mismatch for {sidecar_path}: {key} expected "
            f"count {expected}, got {actual}; profile and checkpoint executions "
            "did not reach the same marker occurrence")


def run_looppoint_pipeline(*, archive_root: str, workload: str,
                            workload_bin: str, interval: int, copies: int,
                            qemu_memory: str | None, max_k: int | None,
                            app_range: str, marker_range: str,
                            excludes=(), cpu_bind="0", mem_bind="0"):
    if copies != 2:
        raise ValueError("LoopPoint prototype requires --copies 2")
    if max_k is not None and max_k != 50:
        raise ValueError("LoopPoint currently fixes SimPoint maxK at 50")
    qemu = load_qemu_paths()
    memory = resolve_qemu_memory(workload_bin, qemu_memory)
    profile_dir = Path(profiling_dir(archive_root, workload))
    profile_logs = Path(profiling_log_dir(archive_root, workload))
    profile_dir.mkdir(parents=True, exist_ok=True)
    discovery_dir = profile_dir / "discovery"
    discovery_dir.mkdir(parents=True, exist_ok=True)
    command = build_profile_command(
        qemu_bin=qemu.qemu, plugin=qemu.looppoint_plugin,
        workload_bin=workload_bin, workload=workload,
        target_dir=str(discovery_dir), interval=interval, copies=copies,
        qemu_memory=memory, app_range=app_range,
        marker_range=marker_range, excludes=excludes)
    wrapped = ["numactl", f"--cpunodebind={cpu_bind}",
               f"--membind={mem_bind}", *command]
    rc = run_logged(wrapped, profile_logs / "discovery.out.log",
                    profile_logs / "discovery.err.log")
    if rc:
        raise RuntimeError(f"LoopPoint discovery profiling failed ({rc}); see {profile_logs}")
    validate_guest_completion(profile_logs / "discovery.out.log")

    discovery_profile = discovery_dir / "looppoint-regions.jsonl"
    validate_complete_profile(discovery_profile)
    selected_loop_markers, loop_report = select_stable_worker_loops(
        discovery_dir / "looppoint-loops.jsonl",
        discovery_dir / "looppoint-loop-bodies.jsonl")
    marker_file = profile_dir / "stable-loop-markers.txt"
    marker_file.write_text("".join(f"{pc}\n" for pc in sorted(selected_loop_markers)),
                           encoding="ascii")
    excluded_work_pcs_file = profile_dir / "spin-loop-work-pcs.txt"
    excluded_work_pcs_file.write_text(
        "".join(f"{pc}\n" for pc in loop_report["spin_excluded_pcs"]),
        encoding="ascii")

    command = build_profile_command(
        qemu_bin=qemu.qemu, plugin=qemu.looppoint_plugin,
        workload_bin=workload_bin, workload=workload,
        target_dir=str(profile_dir), interval=interval, copies=copies,
        qemu_memory=memory, app_range=app_range,
        marker_range=marker_range, excludes=excludes,
        loop_marker_file=marker_file,
        excluded_work_pcs_file=excluded_work_pcs_file)
    wrapped = ["numactl", f"--cpunodebind={cpu_bind}",
               f"--membind={mem_bind}", *command]
    rc = run_logged(wrapped, profile_logs / "profiling.out.log",
                    profile_logs / "profiling.err.log")
    if rc:
        raise RuntimeError(f"LoopPoint selected-loop profiling failed ({rc}); see {profile_logs}")
    validate_guest_completion(profile_logs / "profiling.out.log")

    profile_jsonl = profile_dir / "looppoint-regions.jsonl"
    profile_regions = validate_complete_profile(profile_jsonl)
    loop_trace = profile_dir / "looppoint-loops.jsonl"
    replay_markers, replay_report = select_stable_worker_loops(
        loop_trace, profile_dir / "looppoint-loop-bodies.jsonl")
    validate_loop_replay(
        selected_loop_markers, replay_markers,
        discovery_dir / "looppoint-loops.jsonl", loop_trace)
    spin_candidates = set(loop_report["spin_excluded_pcs"])
    filtered_regions, spin_filter_stats = filter_spin_loop_features(
        profile_regions, spin_candidates)
    write_simpoint_bbv(filtered_regions, profile_dir / "simpoint_bbv.gz")
    (profile_dir / "spin-loop-filter.json").write_text(
        json.dumps(spin_filter_stats, indent=2) + "\n", encoding="utf-8")

    from step_cluster import run_cluster_step
    run_cluster_step(archive_root=archive_root, workload=workload,
                     max_k=50, cpu_bind=cpu_bind,
                     mem_bind=mem_bind, seedkm=123456, seedproj=654321,
                     num_init_seeds=5, projection_dim=100, exact_max_k=True)
    cluster = Path(archive_root) / "cluster-0-0" / workload
    metadata_dir = Path(archive_root) / checkpoint_stage_name() / workload
    metadata_dir.mkdir(parents=True, exist_ok=True)
    profile_jsonl = profile_dir / "looppoint-regions.jsonl"
    json_output = metadata_dir / "looppoint.json"
    targets = metadata_dir / "looppoint.targets.tsv"
    metadata = write_metadata(profile_jsonl, cluster / "simpoints0", cluster / "weights0",
                   json_output, targets)
    report_path = metadata_dir / "looppoint-profile-report.json"
    report = build_profile_report(profile_jsonl, metadata, excludes)
    report["spin_loop_filter"] = spin_filter_stats
    report["loop_selection"] = loop_report
    report["loop_replay"] = replay_report
    report_path.write_text(json.dumps(report, indent=2) + "\n",
                           encoding="utf-8")
    command = build_checkpoint_command(
        qemu_bin=qemu.qemu, workload_bin=workload_bin, workload=workload,
        archive_root=archive_root, target_file=str(targets), copies=copies,
        qemu_memory=memory)
    wrapped = ["numactl", f"--cpunodebind={cpu_bind}",
               f"--membind={mem_bind}", *command]
    logs = Path(checkpoint_log_dir(archive_root, workload))
    rc = run_logged(wrapped, logs / "checkpoint.out.log",
                    logs / "checkpoint.err.log")
    if rc:
        raise RuntimeError(f"LoopPoint marker checkpointing failed ({rc}); see {logs}")
    expected_regions = {str(x["profile_index"]) for x in metadata.values()}
    checkpoint_root = Path(archive_root) / checkpoint_stage_name() / workload
    produced = {p.name for p in checkpoint_root.glob("*/*_1.zstd")}
    expected_files = {f"_{rid}_1.zstd" for rid in expected_regions}
    missing = expected_files - produced
    if missing:
        raise FileNotFoundError(
            f"LoopPoint checkpoint artifacts missing: {sorted(missing)}")
    for filename in expected_files:
        region = filename.removeprefix("_").removesuffix("_1.zstd")
        sidecar = checkpoint_root / region / f"{filename}.markers.json"
        if not sidecar.is_file():
            raise FileNotFoundError(f"LoopPoint marker sidecar missing for {sidecar}")
        item = metadata[region]
        marker = item.get("warmup", {}).get("start", item["simulation"]["start"])
        validate_marker_snapshot(sidecar, marker)
    return metadata


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive-root", required=True)
    parser.add_argument("--workload", required=True)
    parser.add_argument("--workload-bin", required=True)
    parser.add_argument("--interval", type=int, default=100_000_000)
    parser.add_argument("--copies", type=int, default=2)
    parser.add_argument("--qemu-memory")
    parser.add_argument("--max-k", type=int)
    parser.add_argument("--app-range", required=True)
    parser.add_argument("--marker-range", required=True)
    parser.add_argument("--exclude-range", action="append", default=[])
    parser.add_argument("--cpu-bind", default="0")
    parser.add_argument("--mem-bind", default="0")
    args = parser.parse_args()
    run_looppoint_pipeline(
        archive_root=args.archive_root, workload=args.workload,
        workload_bin=args.workload_bin, interval=args.interval,
        copies=args.copies, qemu_memory=args.qemu_memory,
        max_k=args.max_k, app_range=args.app_range,
        marker_range=args.marker_range, excludes=args.exclude_range,
        cpu_bind=args.cpu_bind, mem_bind=args.mem_bind)


if __name__ == "__main__":
    main()
