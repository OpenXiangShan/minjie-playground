# XiangShan Multithread LoopPoint Pipeline Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete and validate the existing partial LoopPoint-style pipeline for selecting regions from one shared-memory multithreaded workload, creating dual-hart XiangShan GCPTs, and restoring them in XiangShan EMU.

**Architecture:** Reuse the existing QEMU plugin, SimPoint tool, QEMU/NEMU GCPT serializer, and XiangShan LibCheckpoint restore path. Tighten the profile-to-trigger contract so marker identity includes hart identity, then validate checkpoint state restore separately from sampling representativeness. Cache contents are not part of the GCPT contract; restored EMU runs begin with cold caches and warm up before measurement.

**Tech Stack:** QEMU C plugins and NEMU C checkpoint path, GLib unit tests, Python `unittest`, SimPoint, XiangShan EMU/LibCheckpoint.

---

## Existing implementation inventory

Already present in the two feature worktrees:

- `qemu-looppoint`: plugin profile collector, sparse per-hart BBV features, backward-branch marker discovery, LoopPoint checkpoint mode, all-hart register serialization, RAM serialization, and marker sidecar.
- `minjie-playground-looppoint`: opt-in CLI path, fixed-seed SimPoint invocation, profile-to-metadata conversion, representative work multipliers, marker target generation, and archive integration.
- XiangShan checkout: `-r` RAM image loading and a separate LibCheckpoint restorer artifact/interface for loading architectural state. The exact GCPT/restorer/workload combination has not passed an end-to-end lock test.

Known limitations to retain explicitly:

- This is a LoopPoint-style adaptation, not a faithful reimplementation of the full paper's DCFG workflow. It currently discovers direct backward branch targets and applies SimPoint to profile-region BBVs.
- Profile and checkpoint trigger now carry marker identity as `(hart, PC, per-hart occurrence count)`, avoiding conflation when both harts execute the same loop PC. This remains subject to runtime affinity and end-to-end verification.
- Dynamic task scheduling, work stealing, and nondeterministic thread-to-hart placement remain unsupported until separately validated.
- The generated GCPT contains architectural state and RAM, not XiangShan L1/L2/L3 state. EMU cache warmup is part of the measurement protocol.

## Implementation and validation tasks

### Task 1: Make profile and trigger marker identity per hart

Files: `qemu-looppoint/include/checkpoint/looppoint-core.h`, `qemu-looppoint/contrib/plugins/looppoint.c`, `qemu-looppoint/target/riscv/multicore.c`, `qemu-looppoint/hw/riscv/nemu.c`, and `minjie-playground-looppoint/scripts/checkpoint/looppoint_metadata.py`.

- [x] Add failing core tests where two harts execute the same marker PC and verify each hart has an independent occurrence count.
- [x] Add failing metadata tests asserting the selected marker's hart ID survives JSONL parsing and target TSV generation.
- [x] Add target-parser unit tests for the hart/PC/count tuple, malformed fields, and out-of-range hart IDs.
- [x] Update marker types and counters to use `(hart, PC, count)` consistently from profile through trigger and sidecar.
- [x] Re-run C sanitizer tests, Python tests, and QEMU build.

### Task 2: Validate joint-region metadata and representative selection

Files: `minjie-playground-looppoint/scripts/checkpoint/looppoint_metadata.py`, `scripts/checkpoint/step_looppoint.py`, and their tests.

- [x] Test and enforce contiguous regions, valid per-hart work vectors, complete SimPoint representative/weight mapping, valid region triggers, and finite positive multipliers.
- [x] Verify SimPoint receives stable hart-tagged BBV coordinates and that each chosen representative maps to exactly one profile region.
- [x] Add a report containing region count, per-hart work, representative IDs, weights, and excluded synchronization ranges.
- [x] Keep the current backward-branch/BBV approach labeled as an approximation; do not describe it as full DCFG LoopPoint.

### Task 3a: Validate in the existing QEMU environment first

- [x] Add a complete profile-to-cluster-to-checkpoint orchestration regression test; fix BBV generation order, missing JSON import and missing metadata assignment.
- [x] Build a two-hart S-mode lock-owner/waiter fixture, with different per-hart register canaries and an expected final shared result.
- [x] Fix LoopPoint instruction-limit initialization; select markers before the exact instruction and materialize TCG global register state before serialization.
- [x] Fix marker sidecar path consumption when generating multiple checkpoints in one execution.
- [x] Require MTTCG for the current checkpoint arrival barrier; reject single-thread TCG instead of hanging.
- [x] Require exact hart/PC/count at trigger time, and verify every generated sidecar against the selected profile marker; add regression coverage for valid non-time-sorted SimPoint cluster output.
- [x] Run the reusable integration runner, inspect both checkpoint images, restore both through matching LibCheckpoint, and require the corrupt-register negative control to fail. Evidence: `looppoint-experiments/20261114-qemu-lock/verified-qemu/result.json`; exit code 0, two successful restores and one expected guest failure.
- [x] Run SPLASH-2 `lu_ncb` through profile, SimPoint 3.2 clustering and six checkpoint targets. The profile is partial (90-second watchdog, 220 completed regions, no completion record). One initial replay showed a 16,498-occurrence marker drift at region 36; the strict rerun matched all six sidecars. Region 48 restored into user/workload code, but the benchmark did not finish in 60 seconds. Full evidence: `looppoint-experiments/20261114-complex-qemu/lu_ncb/validation-report.md`.
- [x] Fix MTTCG profile TB translation race, enable the NEMU ACLINT `rdtime` callback needed by the restored S-mode Linux guest, and reject missed marker counts rather than saving later states.

This QEMU-only gate is independent of EMU. It validates functional restoration
for a small shared-memory fixture, using explicit diagnostic markers. It does
not validate clustering representativeness, W/S/E timing or arbitrary Linux/device
state. Existing EMU binaries and source remain unchanged for this gate.

### Task 3: Validate dual-hart GCPT generation and state restore

Files: QEMU GCPT serializer and checkpoint mode; XiangShan `-r`/LibCheckpoint integration; a small RISC-V bare-metal test fixture and scripts.

- [ ] Confirm generated GCPT contains the expected RAM extent and one architectural-state block per hart, with hart IDs and format/version metadata checked against the matching restorer.
- [ ] Add a dual-hart fixture that records per-hart progress and a shared-memory checksum before checkpoint.
- [ ] Restore the generated GCPT into the XiangShan EMU using the matching LibCheckpoint restorer; verify both harts resume at expected PCs and complete the fixture.
- [ ] Add a lock-owner/waiter case: checkpoint while one hart owns a shared lock and the other waits; after restore verify unlock, waiter progress, and final shared result.
- [ ] Treat cache state as cold after restore and document warmup; do not claim exact cache-state restoration.

### Task 4: Validate slice representativeness

Files: `minjie-playground-looppoint/scripts/checkpoint` comparison/reporting helpers and tests; experiment documentation.

- [ ] Run one complete workload and all selected representative slices with identical binary, input, hart topology, and EMU configuration.
- [ ] Compare full-run elapsed cycles/work against weighted representative results; report relative error and per-region contribution.
- [ ] Measure warmup sensitivity and require both W/S/E marker completion for any reported region.
- [ ] Record that successful restore correctness and sampling accuracy are separate acceptance criteria.

### Task 5: Document operational constraints and final status

Files: `docs/checkpoint/looppoint.md`, `docs/checkpoint/README.md`, and this plan.

- [ ] Document exact profile, cluster, checkpoint, restore, warmup, and measurement commands for the compatible dual-hart fixture.
- [x] Document the difference between gem5-native checkpoints and XiangShan GCPT; do not mix their formats.
- [ ] Mark unsupported workloads and any unverified integration stages explicitly.

## Acceptance gates

- **Selection gate:** selected regions and weights map to profile data; full-run versus weighted-slice error is reported.
- **Checkpoint gate:** every representative produces a complete GCPT and per-hart state metadata.
- **Restore gate:** the matching EMU/restorer runs both harts to completion and passes shared-state and lock assertions.
- **Performance gate:** warmup and measured intervals complete for every selected region, and weighted performance error is reported.

Passing one gate does not imply the others pass. Existing unit tests and successful artifact generation are not evidence of lock recovery or sampling accuracy.
