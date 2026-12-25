"""Validate LoopPoint profile and map SimPoint centroids to checkpoint regions."""
import gzip
import io
import json
import math
from pathlib import Path


def read_regions(path):
    rows = []
    with Path(path).open(encoding="utf-8") as handle:
        for lineno, line in enumerate(handle, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("type") != "region":
                continue
            rows.append(row)
    return rows


def classify_spin_loop_candidates(loop_trace_path):
    """Return conservative branch-PC candidates: load-only repeated loops."""
    candidates = set()
    with Path(loop_trace_path).open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            event = json.loads(line)
            if ((event.get("has_load") or event.get("has_atomic")) and
                    not event.get("has_compute") and
                    not event.get("has_side_effect")):
                candidates.add(_pc(event["branch_pc"]))
    return candidates


def select_stable_worker_loops(loop_trace_path, loop_body_path=None, *,
                               min_iterations=2):
    """Select repeated dynamic backedges with compute evidence.

    Work spread is reported, not thresholded: LoopPoint does not prescribe a
    universal variance cutoff, and variable loop bodies can be legitimate.
    This remains a dynamic candidate finder, not a static DCFG loop proof.
    """
    groups = {}
    with Path(loop_trace_path).open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            event = json.loads(line)
            key = (int(event["hart"]), _pc(event["header_pc"]),
                   _pc(event["branch_pc"]))
            groups.setdefault(key, []).append(event)

    selected = set()
    spin_candidates = set()
    records = []
    for (hart, header_pc, branch_pc), events in sorted(groups.items()):
        iterations = [int(event.get("iteration_work", 0)) for event in events
                      if int(event.get("iteration_work", 0)) > 0]
        if not iterations:
            continue
        mean_work = sum(iterations) / len(iterations)
        spread = (max(iterations) - min(iterations)) / mean_work if mean_work else math.inf
        measured_events = [event for event in events
                           if int(event.get("iteration_work", 0)) > 0]
        compute_fraction = sum(bool(event.get("has_compute")) for event in measured_events) / len(measured_events)
        spin_candidate = bool(measured_events) and all(
            (event.get("has_load") or event.get("has_atomic")) and
            not event.get("has_compute") and
            not event.get("has_side_effect") for event in measured_events)
        if spin_candidate:
            spin_candidates.add(branch_pc)
        stable = (len(iterations) >= min_iterations and
                  compute_fraction > 0 and
                  not spin_candidate)
        if stable:
            selected.add(branch_pc)
        records.append({"hart": hart, "header_pc": header_pc,
                        "branch_pc": branch_pc, "samples": len(iterations),
                        "mean_iteration_work": mean_work,
                        "relative_work_spread": spread,
                        "compute_fraction": compute_fraction,
                        "spin_candidate": spin_candidate,
                        "selected": stable})
    if not selected:
        raise ValueError("no stable worker-loop marker found in discovery profile")
    spin_excluded_pcs = set()
    if loop_body_path is not None:
        with Path(loop_body_path).open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                body = json.loads(line)
                if _pc(body["branch_pc"]) in spin_candidates:
                    spin_excluded_pcs.update(_pc(pc) for pc in body["pcs"])
    return selected, {"minimum_iterations": min_iterations,
                      "work_spread_is_diagnostic_only": True,
                      "selection_rule": "repeated taken edge with compute evidence; spin candidates excluded",
                      "selected_branch_pcs": sorted(selected),
                      "spin_loop_candidates": sorted(spin_candidates),
                      "spin_excluded_pcs": sorted(spin_excluded_pcs),
                      "selected_count": len(selected), "loops": records}


def validate_loop_replay(discovery_markers, replay_markers,
                         discovery_trace=None, replay_trace=None):
    discovery = set(discovery_markers)
    replay = set(replay_markers)
    if discovery != replay:
        raise ValueError(
            "selected-loop replay changed marker set: discovery=%s replay=%s" %
            (sorted(discovery), sorted(replay)))
    if discovery_trace is not None and replay_trace is not None:
        def signature(path):
            result = {}
            with Path(path).open(encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    event = json.loads(line)
                    branch_pc = _pc(event["branch_pc"])
                    if branch_pc in discovery:
                        result.setdefault(branch_pc, []).append(
                            (int(event["hart"]), _pc(event["header_pc"]),
                             int(event["branch_count"])))
            return result
        if signature(discovery_trace) != signature(replay_trace):
            raise ValueError("selected-loop PC/count sequence changed on replay")
    return True


def filter_spin_loop_features(regions, candidate_branch_pcs):
    """Filter loop-backedge BBV coordinates while retaining raw input rows."""
    filtered = []
    removed_features = 0
    removed_counts = 0
    filtered_work = [0, 0]
    raw_work = [0, 0]
    for row in regions:
        copy = dict(row)
        raw_bbv = row.get("raw_bbv", row.get("bbv", {}))
        qemu_filtered_bbv = row.get("bbv", {})
        for hart in range(2):
            filtered_work[hart] += int(row["work"][hart])
            raw_work[hart] += int(row.get("raw_work", row["work"])[hart])
        copy["raw_bbv"] = raw_bbv
        copy["bbv"] = {}
        for feature, count in qemu_filtered_bbv.items():
            end_pc = feature.rsplit(":", 1)[-1]
            if end_pc in candidate_branch_pcs:
                continue
            else:
                copy["bbv"][feature] = count
        removed_features += len(set(raw_bbv) - set(copy["bbv"]))
        removed_counts += sum(int(count) for feature, count in raw_bbv.items()
                              if feature not in copy["bbv"])
        filtered.append(copy)
    return filtered, {"candidate_branch_pcs": sorted(candidate_branch_pcs),
                      "removed_features": removed_features,
                      "removed_bbv_executions": removed_counts,
                      "raw_work": raw_work,
                      "filtered_work": filtered_work,
                      "excluded_work": [raw_work[i] - filtered_work[i]
                                        for i in range(2)]}


def validate_complete_profile(path):
    records = []
    with Path(path).open(encoding="utf-8") as handle:
        for lineno, line in enumerate(handle, 1):
            if line.strip():
                records.append((lineno, json.loads(line)))
    if not records or records[-1][1].get("type") != "complete":
        raise ValueError("LoopPoint profiling did not exit naturally with a complete footer")
    if any(row.get("type") == "complete" for _, row in records[:-1]):
        raise ValueError("LoopPoint profile contains an early or duplicate complete footer")
    regions = [row for _, row in records if row.get("type") == "region"]
    footer = records[-1][1]
    if int(footer.get("regions", -1)) != len(regions):
        raise ValueError("profile footer region count does not match region records")
    work = sum(sum(int(count) for count in row.get("work", []))
               for row in regions)
    raw_work = sum(sum(int(count) for count in row.get("raw_work", row.get("work", [])))
                   for row in regions)
    for row in regions:
        filtered = [int(x) for x in row.get("work", [])]
        raw = [int(x) for x in row.get("raw_work", row.get("work", []))]
        if len(filtered) != len(raw) or any(r < f for r, f in zip(raw, filtered)):
            raise ValueError("profile raw work must cover filtered work")
    if int(footer.get("work", -1)) != work:
        raise ValueError("profile footer work total does not match region records")
    if int(footer.get("raw_work", raw_work)) != raw_work:
        raise ValueError("profile footer raw work total does not match region records")
    pre_region_work = int(footer.get("pre_region_work", 0))
    post_region_work = int(footer.get("post_region_work", 0))
    if int(footer.get("total_work", raw_work + pre_region_work + post_region_work)) != raw_work + pre_region_work + post_region_work:
        raise ValueError("profile total work does not match raw region, pre-region, and post-region work")
    if not regions:
        raise ValueError("LoopPoint profiling produced no complete regions")
    return regions


def write_simpoint_bbv(regions, output_path):
    if not regions:
        raise ValueError("LoopPoint profiling produced no complete regions")
    regions = sorted(regions, key=lambda row: int(row["index"]))
    indices = [int(row["index"]) for row in regions]
    if indices != list(range(len(indices))):
        raise ValueError("profile indices must be contiguous from zero")
    features = sorted({feature for row in regions
                       for feature in row.get("bbv", {})})
    feature_ids = {feature: i + 1 for i, feature in enumerate(features)}
    with Path(output_path).open("wb") as raw, gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, mtime=0) as compressed, \
            io.TextIOWrapper(compressed, encoding="ascii", newline="\n") as handle:
        for row in regions:
            vector = row.get("bbv", {})
            entries = sorted((feature_ids[key], int(value))
                             for key, value in vector.items())
            handle.write("T")
            for feature_id, count in entries:
                if count > 0:
                    handle.write(f":{feature_id}:{count} ")
            handle.write("\n")
    return feature_ids


def validate_regions_against_simpoint(regions, simpoints_path, weights_path):
    indices = [int(row["index"]) for row in regions]
    points = []
    with Path(simpoints_path).open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                points.append(int(line.split()[0]))
    if len(points) != len(set(points)):
        raise ValueError("SimPoint representatives must be unique")
    if any(point not in indices for point in points):
        raise ValueError("SimPoint representative has no LoopPoint profile region")
    weights = []
    with Path(weights_path).open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                weights.append(float(line.split()[0]))
    if len(weights) != len(points):
        raise ValueError("each representative must have exactly one cluster weight")
    return True


def _pc(value):
    if type(value) not in (str, int):
        raise ValueError("PC must be a non-negative integer or hexadecimal string")
    pc = int(value, 0) if isinstance(value, str) else value
    if pc < 0 or pc >= 1 << 64:
        raise ValueError("PC is outside the RV64 address range")
    return hex(pc)


def _count(value):
    if type(value) not in (str, int):
        raise ValueError("marker counts must be integers")
    n = int(value)
    if n < 1:
        raise ValueError("marker counts are one-based and must be positive")
    return str(n)


def _marker(row, edge):
    marker = row.get(edge)
    if (not marker or not {"hart", "pc", "count"} <= marker.keys()):
        raise ValueError(f"region {row.get('index')} is missing its {edge} marker")
    if type(marker["hart"]) is not int:
        raise ValueError("marker hart must be an integer")
    hart = marker["hart"]
    if hart not in (0, 1):
        raise ValueError(f"region {row.get('index')} has unsupported marker hart {hart}")
    kind = marker.get("kind", "pc")
    if kind not in ("pc", "taken"):
        raise ValueError(f"region {row.get('index')} has unsupported marker kind {kind}")
    result = {"source_hart": hart, "pc": _pc(marker["pc"]),
              "count": _count(marker["count"]), "kind": kind}
    if kind == "taken":
        if not {"branch_pc", "branch_count"} <= marker.keys():
            raise ValueError(f"region {row.get('index')} is missing branch provenance")
        result["branch_pc"] = _pc(marker["branch_pc"])
        result["branch_count"] = _count(marker["branch_count"])
    return result


def read_cluster_labels(path, region_count):
    """Read SimPoint 3.2's ordered ``cluster_id distance`` records."""
    labels = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            fields = line.split()
            if len(fields) != 2:
                raise ValueError("each cluster label needs cluster_id and distance")
            cluster, distance = int(fields[0]), float(fields[1])
            if cluster < 0 or not math.isfinite(distance) or distance < 0:
                raise ValueError("invalid cluster label or centroid distance")
            labels.append(cluster)
    if len(labels) != region_count:
        raise ValueError("cluster labels must cover every profile region exactly once")
    return labels


def checkpoint_target(item):
    marker = item.get("warmup", {}).get("start", item["simulation"]["start"])
    if marker["kind"] == "taken":
        return marker["branch_pc"], marker["branch_count"], marker["kind"]
    return marker["pc"], marker["count"], marker["kind"]


def build_looppoint_metadata(profiles, simpoints_path, weights_path, *,
                             labels_path=None, warmup_regions=1):
    if not isinstance(warmup_regions, int) or warmup_regions < 0:
        raise ValueError("warmup_regions must be a non-negative integer")
    rows = sorted(profiles, key=lambda row: int(row["index"]))
    if not rows or [int(row["index"]) for row in rows] != list(range(len(rows))):
        raise ValueError("profile indices must be contiguous from zero")

    work = []
    for row in rows:
        if "work" not in row or len(row["work"]) != 2:
            raise ValueError("each profile region requires two per-hart work counts")
        hart_work = [int(x) for x in row["work"]]
        if any(x < 0 for x in hart_work):
            raise ValueError("per-hart work counts must be non-negative")
        value = sum(hart_work)
        if value <= 0:
            raise ValueError("zero-work regions cannot represent execution")
        for edge in ("start", "end"):
            _marker(row, edge)
        work.append(value)

    representatives = {}
    with Path(simpoints_path).open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                point, cluster = line.split()[:2]
                point, cluster = int(point), int(cluster)
                if (point in representatives or not 0 <= point < len(rows) or
                        cluster < 0 or cluster in representatives.values()):
                    raise ValueError("SimPoint references a duplicate or missing profile interval")
                representatives[point] = cluster
    weights = {}
    with Path(weights_path).open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                weight, cluster = line.split()[:2]
                cluster = int(cluster)
                if cluster in weights:
                    raise ValueError("duplicate SimPoint cluster weight")
                weights[cluster] = float(weight)
    if not representatives or set(representatives.values()) != set(weights):
        raise ValueError("representative clusters and weight clusters do not match")
    if (any(not math.isfinite(w) or w <= 0 for w in weights.values()) or
            abs(sum(weights.values()) - 1.0) > 1e-5):
        raise ValueError("SimPoint cluster weights must be finite, positive, and sum approximately to one")

    labels_path = (Path(labels_path) if labels_path is not None else
                   Path(simpoints_path).with_name("labels0"))
    labels = read_cluster_labels(labels_path, len(rows))
    if set(labels) != set(weights):
        raise ValueError("label clusters and representative clusters do not match")
    cluster_work = {cluster: 0 for cluster in weights}
    cluster_size = {cluster: 0 for cluster in weights}
    for point, cluster in enumerate(labels):
        cluster_work[cluster] += work[point]
        cluster_size[cluster] += 1
    for point, cluster in representatives.items():
        if labels[point] != cluster:
            raise ValueError("representative is not a member of its cluster")
        if not math.isclose(weights[cluster], cluster_size[cluster] / len(rows),
                            abs_tol=1e-5, rel_tol=1e-5):
            raise ValueError("SimPoint interval weight does not match cluster labels")

    total_work = sum(work)
    result = {}
    for point, cluster in sorted(representatives.items(), key=lambda item: item[1]):
        row = rows[point]
        start = _marker(row, "start")
        end = _marker(row, "end")
        multiplier = cluster_work[cluster] / work[point]
        if not math.isfinite(multiplier) or multiplier <= 0:
            raise ValueError("representative multiplier must be finite and positive")
        item = {"simulation": {"start": start, "end": end},
                "multiplier": multiplier,
                "profile_index": point,
                "simpoint_cluster": cluster,
                "cluster_weight": cluster_work[cluster] / total_work,
                "simpoint_weight": weights[cluster],
                "weight_basis": "filtered_work",
                "cluster_work": cluster_work[cluster],
                "cluster_region_count": cluster_size[cluster],
                "warmup_region_count": min(point, warmup_regions),
                "representative_work": work[point],
                "feature_fingerprint": row.get("fingerprint")}
        if point > 0 and warmup_regions:
            prev = _marker(rows[max(0, point - warmup_regions)], "start")
            item["warmup"] = {"start": prev, "end": start}
        result[str(point)] = item
    # Different representatives can share a warmup start. Save that system state
    # once and explicitly point both slices at the same checkpoint archive.
    targets = {}
    for region, item in sorted(result.items(), key=lambda pair: int(pair[0])):
        target = checkpoint_target(item)
        item["checkpoint_region"] = targets.setdefault(target, region)
    return result


def write_metadata(profile_path, simpoints_path, weights_path, json_output,
                   targets_output, *, labels_path=None, warmup_regions=1):
    rows = validate_complete_profile(profile_path)
    validate_regions_against_simpoint(rows, simpoints_path, weights_path)
    metadata = build_looppoint_metadata(
        rows, simpoints_path, weights_path, labels_path=labels_path,
        warmup_regions=warmup_regions)
    Path(json_output).write_text(json.dumps(metadata, indent=2) + "\n",
                                 encoding="utf-8")
    # TSV is consumed by the QEMU GCPT marker-trigger path.
    with Path(targets_output).open("w", encoding="utf-8") as handle:
        for region, item in sorted(metadata.items(),
                                   key=lambda pair: pair[1]["profile_index"]):
            if item["checkpoint_region"] != region:
                continue
            pc, count, kind = checkpoint_target(item)
            print("\t".join([region, pc, count, kind]), file=handle)
    return metadata


def build_profile_report(profile_path, metadata, excludes=()):
    rows = read_regions(profile_path)
    per_hart_work = [0, 0]
    raw_per_hart_work = [0, 0]
    for row in rows:
        if len(row.get("work", [])) != 2:
            raise ValueError("each profile region requires two per-hart work counts")
        for hart in range(2):
            count = int(row["work"][hart])
            if count < 0:
                raise ValueError("per-hart work counts must be non-negative")
            per_hart_work[hart] += count
            raw_per_hart_work[hart] += int(row.get("raw_work", row["work"])[hart])
    representatives = []
    for region, item in sorted(metadata.items(),
                               key=lambda pair: pair[1]["profile_index"]):
        representatives.append({
            "region": int(region),
            "profile_index": item["profile_index"],
            "cluster": item["simpoint_cluster"],
            "weight": item["cluster_weight"],
            "multiplier": item["multiplier"],
        })
    records = [json.loads(line) for line in Path(profile_path).read_text(
        encoding="utf-8").splitlines() if line.strip()]
    footer = next((record for record in reversed(records)
                   if record.get("type") == "complete"), {})
    total_work = int(footer.get("total_work", sum(raw_per_hart_work)))
    pre_region_work = int(footer.get("pre_region_work", 0))
    post_region_work = int(footer.get("post_region_work", 0))
    return {
        "profile_region_count": len(rows),
        "per_hart_work": per_hart_work,
        "raw_per_hart_work": raw_per_hart_work,
        "excluded_per_hart_work": [raw_per_hart_work[i] - per_hart_work[i]
                                    for i in range(2)],
        "pre_region_work": pre_region_work,
        "post_region_work": post_region_work,
        "total_work": total_work,
        "raw_profile_coverage": (sum(raw_per_hart_work) / total_work
                                 if total_work else 0.0),
        "excluded_synchronization_ranges": list(excludes),
        "representatives": representatives,
    }
