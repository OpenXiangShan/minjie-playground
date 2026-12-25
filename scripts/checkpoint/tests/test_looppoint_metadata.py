import json
import tempfile
import unittest
from pathlib import Path

from looppoint_metadata import (build_looppoint_metadata,
                                build_profile_report,
                                classify_spin_loop_candidates,
                                select_stable_worker_loops,
                                validate_loop_replay,
                                validate_complete_profile,
                                validate_regions_against_simpoint,
                                write_simpoint_bbv, write_metadata,
                                filter_spin_loop_features)
import gzip

class LoopPointMetadataTests(unittest.TestCase):
    def test_spin_loop_candidates_filter_bbv_but_preserve_raw_profile(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            loops = root / "loops.jsonl"
            loops.write_text(
                '{"header_pc":"0x100","branch_pc":"0x10c",'
                '"has_load":true,"has_compute":false,"has_side_effect":false}\n'
                '{"header_pc":"0x200","branch_pc":"0x20c",'
                '"has_load":true,"has_compute":true,"has_side_effect":false}\n',
                encoding="utf-8")
            candidates = classify_spin_loop_candidates(loops)
            self.assertEqual(candidates, {"0x10c"})
            regions = [{"index": 0, "bbv": {"hart0:0x10c": 9,
                                              "hart0:0x20c": 4},
                        "work": [4, 0], "raw_work": [13, 0]}]
            filtered, stats = filter_spin_loop_features(regions, candidates)
            self.assertEqual(filtered[0]["bbv"], {"hart0:0x20c": 4})
            self.assertEqual(regions[0]["bbv"]["hart0:0x10c"], 9)
            self.assertEqual(stats["removed_features"], 1)

    def test_stable_loop_selector_requires_repetition_and_compute(self):
        with tempfile.TemporaryDirectory() as td:
            trace = Path(td) / "loops.jsonl"
            bodies = Path(td) / "loop-bodies.jsonl"
            events = []
            for i in range(10):
                events.append({"hart": 0, "header_pc": "0x100", "branch_pc": "0x10c",
                               "iteration_work": 20 + (i % 2),
                               "has_load": True, "has_compute": True,
                               "has_side_effect": False})
            for _ in range(10):
                events.append({"hart": 0, "header_pc": "0x200", "branch_pc": "0x20c",
                               "iteration_work": 3, "has_load": True,
                               "has_compute": False, "has_side_effect": False})
            trace.write_text("".join(json.dumps(event) + "\n" for event in events))
            bodies.write_text(
                '{"branch_pc":"0x20c","pcs":["0x200","0x204","0x208","0x20c"]}\n',
                encoding="utf-8")
            selected, report = select_stable_worker_loops(
                trace, bodies, min_iterations=8)
        self.assertEqual(selected, {"0x10c"})
        self.assertIn("0x20c", report["spin_loop_candidates"])
        self.assertEqual(set(report["spin_excluded_pcs"]),
                         {"0x200", "0x204", "0x208", "0x20c"})
        self.assertEqual(report["selected_count"], 1)

    def test_selected_loop_set_must_repeat_in_final_profile(self):
        self.assertTrue(validate_loop_replay({"0x10c"}, ["0x10c"]))
        with self.assertRaisesRegex(ValueError, "changed marker set"):
            validate_loop_replay({"0x10c"}, {"0x10c", "0x20c"})
        with tempfile.TemporaryDirectory() as td:
            discovery = Path(td) / "discovery.jsonl"
            replay = Path(td) / "replay.jsonl"
            event = {"hart": 0, "header_pc": "0x100", "branch_pc": "0x10c",
                     "branch_count": 10}
            discovery.write_text(json.dumps(event) + "\n")
            replay.write_text(json.dumps(event) + "\n")
            validate_loop_replay({"0x10c"}, {"0x10c"}, discovery, replay)
            event["branch_count"] = 11
            replay.write_text(json.dumps(event) + "\n")
            with self.assertRaisesRegex(ValueError, "PC/count sequence"):
                validate_loop_replay({"0x10c"}, {"0x10c"}, discovery, replay)

    def test_incomplete_or_inconsistent_profile_cannot_be_clustered(self):
        with tempfile.TemporaryDirectory() as td:
            profile = Path(td) / "profile.jsonl"
            profile.write_text(
                '{"type":"region","index":0,"work":[2,3]}\n',
                encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "complete footer"):
                validate_complete_profile(profile)
            profile.write_text(
                '{"type":"region","index":0,"work":[2,3],"raw_work":[4,5]}\n'
                '{"type":"complete","regions":1,"work":5,"raw_work":8}\n',
                encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "raw work total"):
                validate_complete_profile(profile)

    def test_selects_centroid_regions_and_preserves_warmup(self):
        profiles = [
            {"index": 0, "start": {"hart": 0, "pc": "0x100", "count": "1"}, "end": {"hart": 1, "pc": "0x104", "count": "1"}, "work": [10, 10], "bbv": {"1": 10}},
            {"index": 1, "start": {"hart": 1, "pc": "0x104", "count": "2"}, "end": {"hart": 0, "pc": "0x108", "count": "1"}, "work": [20, 10], "bbv": {"2": 30}},
            {"index": 2, "start": {"hart": 0, "pc": "0x108", "count": "2"}, "end": {"hart": 1, "pc": "0x10c", "count": "1"}, "work": [20, 20], "bbv": {"1": 40}},
        ]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "simpoints0").write_text("0 0\n2 1\n")
            (p / "weights0").write_text("0.666667 0\n0.333333 1\n")
            (p / "labels0").write_text("0 0\n0 0.1\n1 0\n")
            out = build_looppoint_metadata(profiles, p / "simpoints0", p / "weights0")
        self.assertEqual(set(out), {"0", "2"})
        self.assertEqual(out["0"]["simulation"]["start"],
                         {"source_hart": 0, "pc": "0x100", "count": "1",
                          "kind": "pc"})
        self.assertNotIn("warmup", out["0"])
        self.assertEqual(out["2"]["warmup"]["start"],
                         {"source_hart": 1, "pc": "0x104", "count": "2",
                          "kind": "pc"})
        self.assertEqual(out["2"]["simulation"]["start"],
                         {"source_hart": 0, "pc": "0x108", "count": "2",
                          "kind": "pc"})
        self.assertAlmostEqual(out["0"]["multiplier"], 2.5)
        self.assertAlmostEqual(out["2"]["multiplier"], 1.0)

    def test_marker_target_tsv_uses_global_pc_count_pair(self):
        profiles = [{"type": "region", "index": 0,
                     "start": {"hart": 1, "pc": "0x100", "count": "3",
                               "kind": "pc"},
                     "end": {"hart": 0, "pc": "0x200", "count": "4",
                              "kind": "taken", "branch_pc": "0x1fc",
                              "branch_count": "4"},
                     "work": [5, 6], "bbv": {"hart0:0x20": 5}}]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "profile.jsonl").write_text(
                json.dumps(profiles[0]) + "\n" +
                json.dumps({"type": "complete", "regions": 1, "work": 11}) + "\n")
            (p / "simpoints0").write_text("0 0\n")
            (p / "weights0").write_text("1.0 0\n")
            (p / "labels0").write_text("0 0\n")
            write_metadata(p / "profile.jsonl", p / "simpoints0",
                           p / "weights0", p / "metadata.json", p / "targets.tsv")
            self.assertEqual((p / "targets.tsv").read_text().strip(),
                             "0\t0x100\t3\tpc")

    def test_profile_report_summarizes_work_representatives_and_exclusions(self):
        with tempfile.TemporaryDirectory() as td:
            profile = Path(td) / "profile.jsonl"
            profile.write_text(
                '{"type":"region","index":0,"work":[7,11]}\n'
                '{"type":"region","index":1,"work":[13,17]}\n')
            report = build_profile_report(profile, {
                "1": {"profile_index": 1, "simpoint_cluster": 0,
                      "cluster_weight": 1.0, "multiplier": 2.0}},
                ["0x1000:0x1100"])
        self.assertEqual(report["profile_region_count"], 2)
        self.assertEqual(report["per_hart_work"], [20, 28])
        self.assertEqual(report["raw_per_hart_work"], [20, 28])
        self.assertEqual(report["excluded_per_hart_work"], [0, 0])
        self.assertEqual(report["representatives"][0]["profile_index"], 1)
        self.assertEqual(report["excluded_synchronization_ranges"],
                         ["0x1000:0x1100"])

    def test_rejects_duplicate_or_noncontiguous_profile_indices(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td); (p/'s').write_text('0 0\n'); (p/'w').write_text('1 0\n')
            profiles=[{"index":1,"start":{"pc":"1","count":"1"},"end":{"pc":"2","count":"1"},"work":[1,1]}]
            with self.assertRaises(ValueError): build_looppoint_metadata(profiles,p/'s',p/'w')

    def test_rejects_zero_work_and_missing_cluster_weight(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td); (p/'s').write_text('0 0\n'); (p/'w').write_text('1 1\n')
            profiles=[{"index":0,"start":{"pc":"1","count":"1"},"end":{"pc":"2","count":"1"},"work":[0,0]}]
            with self.assertRaises(ValueError): build_looppoint_metadata(profiles,p/'s',p/'w')

    def test_rejects_nonfinite_weights_and_negative_hart_work(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "s").write_text("0 0\n")
            (p / "w").write_text("nan 0\n")
            profile = [{"index": 0,
                        "start": {"hart": 0, "pc": "0x100", "count": "1"},
                        "end": {"hart": 1, "pc": "0x104", "count": "1"},
                        "work": [2, 3]}]
            with self.assertRaisesRegex(ValueError, "finite"):
                build_looppoint_metadata(profile, p / "s", p / "w")

            (p / "w").write_text("1.0 0\n")
            profile[0]["work"] = [-1, 3]
            with self.assertRaisesRegex(ValueError, "non-negative"):
                build_looppoint_metadata(profile, p / "s", p / "w")

    def test_rejects_marker_without_valid_hart_identity(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "s").write_text("0 0\n")
            (p / "w").write_text("1 0\n")
            profiles = [{"index": 0,
                         "start": {"pc": "0x100", "count": "1"},
                         "end": {"hart": 1, "pc": "0x104", "count": "1"},
                         "work": [1, 1]}]
            with self.assertRaisesRegex(ValueError, "start marker"):
                build_looppoint_metadata(profiles, p / "s", p / "w")

            profiles[0]["start"]["hart"] = 2
            with self.assertRaisesRegex(ValueError, "unsupported marker hart"):
                build_looppoint_metadata(profiles, p / "s", p / "w")

    def test_rejects_unknown_marker_trigger_kind(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "s").write_text("0 0\n")
            (p / "w").write_text("1 0\n")
            profiles = [{"index": 0,
                         "start": {"hart": 0, "pc": "0x100", "count": "1",
                                   "kind": "conditional"},
                         "end": {"hart": 0, "pc": "0x104", "count": "1"},
                         "work": [1, 1]}]
            with self.assertRaisesRegex(ValueError, "unsupported marker kind"):
                build_looppoint_metadata(profiles, p / "s", p / "w")

    def test_sparse_per_hart_features_get_stable_sorted_bbv_ids(self):
        regions=[
            {"index":1,"bbv":{"hart1:0x20":3,"hart0:0x20":4}},
            {"index":0,"bbv":{"hart0:0x20":2}},
        ]
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"bbv.gz"
            ids=write_simpoint_bbv(regions,p)
            with gzip.open(p,"rt",encoding="ascii") as f: lines=f.read().splitlines()
        self.assertEqual(ids["hart0:0x20"],1)
        self.assertEqual(ids["hart1:0x20"],2)
        self.assertEqual(lines,["T:1:2 ","T:1:4 :2:3 "])

    def test_bbv_writer_rejects_empty_or_gapped_regions(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"empty.gz"
            with self.assertRaises(ValueError): write_simpoint_bbv([],p)
            with self.assertRaises(ValueError):
                write_simpoint_bbv([{"index":1,"bbv":{}}],p)

    def test_simpoint_points_must_map_to_profile_intervals(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td); (p/'s').write_text('4 0\n'); (p/'w').write_text('1 0\n')
            with self.assertRaises(ValueError):
                validate_regions_against_simpoint(
                    [{"index":0,"bbv":{}}],p/'s',p/'w')

    def test_simpoint_representatives_may_follow_cluster_order_not_time_order(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "s").write_text("22 0\n1 1\n48 2\n")
            (p / "w").write_text("0.2 0\n0.3 1\n0.5 2\n")
            regions = [{"index": i, "bbv": {}} for i in range(49)]
            self.assertTrue(validate_regions_against_simpoint(
                regions, p / "s", p / "w"))

if __name__ == '__main__': unittest.main()
