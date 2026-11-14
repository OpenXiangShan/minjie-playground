"""Validate LoopPoint profile and map SimPoint centroids to checkpoint regions."""
import gzip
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
    if int(footer.get("work", -1)) != work:
        raise ValueError("profile footer work total does not match region records")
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
    with gzip.open(output_path, "wt", encoding="ascii", newline="\n") as handle:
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
    return hex(int(value, 0) if isinstance(value, str) else int(value))


def _count(value):
    n = int(value)
    if n < 1:
        raise ValueError("marker counts are one-based and must be positive")
    return str(n)


def _marker(row, edge):
    marker = row.get(edge)
    if (not marker or not {"hart", "pc", "count"} <= marker.keys()):
        raise ValueError(f"region {row.get('index')} is missing its {edge} marker")
    hart = int(marker["hart"])
    if hart not in (0, 1):
        raise ValueError(f"region {row.get('index')} has unsupported marker hart {hart}")
    kind = marker.get("kind", "pc")
    if kind not in ("pc", "taken"):
        raise ValueError(f"region {row.get('index')} has unsupported marker kind {kind}")
    return {"source_hart": hart, "pc": _pc(marker["pc"]),
            "count": _count(marker["count"]),
            "kind": kind}


def build_looppoint_metadata(profiles, simpoints_path, weights_path):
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
                if point in representatives or point >= len(rows):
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
            abs(sum(weights.values()) - 1.0) > 0.02):
        raise ValueError("SimPoint cluster weights must be finite, positive, and sum approximately to one")

    total_work = sum(work)
    result = {}
    for point, cluster in sorted(representatives.items(), key=lambda item: item[1]):
        row = rows[point]
        start = _marker(row, "start")
        end = _marker(row, "end")
        multiplier = weights[cluster] * total_work / work[point]
        if not math.isfinite(multiplier) or multiplier <= 0:
            raise ValueError("representative multiplier must be finite and positive")
        item = {"simulation": {"start": start, "end": end},
                "multiplier": multiplier,
                "profile_index": point,
                "simpoint_cluster": cluster,
                "cluster_weight": weights[cluster],
                "representative_work": work[point],
                "feature_fingerprint": row.get("fingerprint")}
        if point > 0:
            prev = _marker(rows[point - 1], "start")
            item["warmup"] = {"start": prev, "end": start}
        result[str(point)] = item
    return result


def write_metadata(profile_path, simpoints_path, weights_path, json_output,
                   targets_output):
    rows = validate_complete_profile(profile_path)
    validate_regions_against_simpoint(rows, simpoints_path, weights_path)
    write_simpoint_bbv(rows, Path(profile_path).with_name("simpoint_bbv.gz"))
    metadata = build_looppoint_metadata(rows, simpoints_path, weights_path)
    Path(json_output).write_text(json.dumps(metadata, indent=2) + "\n",
                                 encoding="utf-8")
    # TSV is consumed by the QEMU GCPT marker-trigger path.
    with Path(targets_output).open("w", encoding="utf-8") as handle:
        for region, item in sorted(metadata.items(),
                                   key=lambda pair: pair[1]["profile_index"]):
            warmup = item.get("warmup")
            w = warmup["start"] if warmup else item["simulation"]["start"]
            print("\t".join([region, w["pc"], w["count"], w["kind"]]),
                  file=handle)
    return metadata


def build_profile_report(profile_path, metadata, excludes=()):
    rows = read_regions(profile_path)
    per_hart_work = [0, 0]
    for row in rows:
        if len(row.get("work", [])) != 2:
            raise ValueError("each profile region requires two per-hart work counts")
        for hart in range(2):
            count = int(row["work"][hart])
            if count < 0:
                raise ValueError("per-hart work counts must be non-negative")
            per_hart_work[hart] += count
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
    return {
        "profile_region_count": len(rows),
        "per_hart_work": per_hart_work,
        "excluded_synchronization_ranges": list(excludes),
        "representatives": representatives,
    }
