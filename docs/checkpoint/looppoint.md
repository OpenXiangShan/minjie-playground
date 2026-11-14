# Experimental Two-Hart LoopPoint Pipeline

This opt-in path adapts the official gem5 LoopPoint analysis and PC-count
trigger model to QEMU/NEMU, then uses the existing SimPoint 3.2 executable for
K-means/BIC clustering and XiangShan's GCPT format for snapshots. The ordinary
`--sampling-method simpoint` path is separate and unchanged.

## Design

The implementation follows the official gem5 split between analysis and
checkpoint triggering:

1. QEMU's instruction plugin filters a configured user/application address
   range and explicit synchronization/runtime exclusions. It counts valid
   instruction work globally across the two harts and closes an interval at a
   direct backward-control instruction after the work threshold is met. A
   branch is accepted as a marker only after the next executed PC confirms the
   backward target was actually taken.
2. Each region records per-hart work and a sparse per-hart BBV keyed by
   `(hart, basic-block-ending control PC)`. Per-hart coordinates are
   concatenated for clustering so imbalance remains observable. A global BBV
   and BB instruction-length map are retained in JSONL for diagnostics and
   comparison with gem5's analyzer.
3. SimPoint is used only as the K-means/BIC engine. This pipeline fixes
   `-dim 100`, `-maxK 50`, five initialization seeds, 1000 iterations, and
   deterministic `seedkm=123456`, `seedproj=654321`. The SimPoint region ID is
   mapped back to its profile record; cluster weights are retained and the
   centroid-nearest representative is the selected region produced by
   SimPoint.
4. Region checkpoint targets use a **global `(PC, occurrence count)`** pair.
   Targets record whether they mean a normal PC boundary or a taken backward
   branch. Taken-branch targets are confirmed by observing the next executed
   PC, and the checkpoint is captured at that destination. The observed hart
   is stored as `source_hart` for diagnostics only. This matches gem5's shared
   `PcCountTrackerManager` count model, where all per-core trackers update one
   count per PC. QEMU requires an exact count and trigger kind; a missed or
   non-taken target aborts instead of saving a later state.
5. At a target, the QEMU/NEMU extension stops both vCPU threads at instruction
   boundaries, serializes every hart's architectural state plus shared
   physical RAM into GCPT, and writes a marker-count sidecar. This is not a
   gem5 checkpoint and does not include XiangShan cache contents.

The collector uses QEMU instruction-execution callbacks, not gem5's committed
instruction probe. It therefore cannot claim cycle/retirement equivalence, and
its direct-backward-branch interval boundaries are not the paper's full
DCFG-derived loop/work-unit identification. The HPCA 2022 methodology also
describes PinPlay constrained whole-program analysis, synchronization/spin
filtering, and concatenated per-thread signatures; those are not supplied
automatically by the gem5 in-tree analyzer or by this port. SimPoint itself is
not the incompatibility: its clustering engine is reused after LoopPoint-style
regions and features are constructed.

## Preconditions

- Exactly two RISC-V harts, QEMU system emulation, and MTTCG (`thread=multi`).
- Fixed/static thread-to-hart placement and repeatable workload execution.
  Dynamic work stealing and nondeterministic task placement are unsupported.
- Correct app, marker, and synchronization/runtime exclusion ranges for the
  exact binary. Empty exclusions are rejected.
- The collector does not read privilege mode from plugin callbacks; the app
  range is the privilege/workload filter. Mixed-mode system workloads must
  ensure that range excludes kernel execution.
- Profile must end naturally, report NEMU `HIT GOOD TRAP`, and contain a
  complete footer whose region and work totals match all region records.
  Watchdog-truncated or guest-failed profiles cannot be clustered.
- QEMU plugin and checkpoint replay must execute the same binary and inputs.
  Sidecar PC counts are checked against profile targets.

## Build And Run

Build the QEMU system binary and collector plugin from the modified source:

```bash
ninja -C "$QEMU_BUILD" qemu-system-riscv64 contrib/plugins/liblooppoint.so
```

Set `NEMU_HOME` and `QEMU_HOME` according to `generate_checkpoint.py`, then run
with workload-specific ranges extracted from the exact workload binary:

```bash
python3 scripts/checkpoint/generate_checkpoint.py \
  --input-path /path/to/workload.fw_payload.bin \
  --name workload --archive-id workload-looppoint \
  --sampling-method looppoint --copies 2 --interval 100000000 \
  --app-range 0xAPP_BEGIN:0xAPP_END \
  --marker-range 0xMARKER_BEGIN:0xMARKER_END \
  --exclude-range 0xSYNC_BEGIN:0xSYNC_END
```

The address tokens are placeholders, not literal values. Artifacts include the
profile JSONL, compressed SimPoint BBV, SimPoint outputs, LoopPoint metadata and
target TSV, GCPT files, and marker sidecars. Target TSV columns are
`region_id`, `pc`, `global_count`, `kind`, where `kind` is `pc` or `taken`.
A `taken` target's saved architectural PC is the branch destination; the marker
PC/count in the sidecar identifies the executed loop branch.

## Validation Gates

1. Unit tests: global PC counts shared across harts; global work threshold;
   per-hart/global BBVs; branch-PC markers; filters; exact target matching;
   metadata mapping; and clustering parameters.
2. Profile integrity: natural process exit and valid completion footer.
3. GCPT functional restore: restore every hart and shared RAM; exercise a
   lock-owner/waiter state and verify lock release, waiter progress, canaries,
   and final shared result.
4. Slice validity: finish each selected interval after restore, run W/S/E
   warmup/measurement consistently, and compare weighted estimates against a
   complete unsliced run. Restore success is not evidence of sampling accuracy.

The lock fixture validates QEMU GCPT functional restore only; it does not
validate representative selection, full application/device coverage, EMU
compatibility, cache warmup, or performance accuracy. The recorded `lu_ncb`
trial is partial: the profile was externally truncated at 220 regions and has
no complete footer, so it is rejected by the current pipeline and is not valid
coverage or accuracy evidence. Its previously generated checkpoints are
historical artifacts, not proof that a complete LoopPoint run passed.
