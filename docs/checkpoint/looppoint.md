# Experimental Two-Hart LoopPoint Pipeline

运行、测试与审计命令的统一入口见 [LoopPoint 运行与测试命令手册](looppoint-run-and-test.md)。

中文阶段设计、输入输出契约和验收状态见
[looppoint-gem5-design.md](looppoint-gem5-design.md)。

This opt-in path adapts the official gem5 LoopPoint analysis and PC-count
trigger model to QEMU/NEMU, then uses the existing SimPoint 3.2 executable for
K-means/BIC clustering and XiangShan's GCPT format for snapshots. The ordinary
`--sampling-method simpoint` path is separate and unchanged.

## 独立中端：接入你移植的前端

前端生成完整、已过滤的 `looppoint-regions.jsonl` 后，可直接运行下列命令。此入口不运行 QEMU、不重新发现 loop，也不再应用旧 spin filter；不要求 `NEMU_HOME`。

```bash
python3 scripts/checkpoint/looppoint_middle.py \
  --profile /path/to/frontend/looppoint-regions.jsonl \
  --simpoint-bin /path/to/simpoint \
  --output-dir /path/to/new-middle-output \
  --warmup-regions 1
```

`output-dir` 必须不存在或为空。成功时 `looppoint-middle-manifest.json` 的 status 为 `complete`，保存 profile/BBV/SimPoint binary/实现与产物 hash、实际命令、退出码和耗时；cluster log 保留工具报告。失败会抛出错误；已启动运行会写 failed manifest 并移除 target TSV，不能继续用部分产物生成 checkpoint。

输出包括归档 profile、`simpoint_bbv.gz`、`feature-map.json`、`simpoints0`、`weights0`、完整 `labels0`、`looppoint.json`、`looppoint.targets.tsv` 和 profile report。完整格式见设计报告第 3 节。

**权重兼容性：**`simpoint_weight` 保留 region 数量占比；`cluster_weight` 现在是 filtered work 占比；`multiplier = cluster_work / representative_work`，cluster work 由完整 labels 核算。读取旧 metadata 的使用方必须核对该口径。多个代表点可能共用 W，恢复时通过 `checkpoint_region` 查找对应 GCPT，不应假设 checkpoint ID 总与代表 region ID 一致。

`warmup-regions=0` 从 S 保存；默认 1 向前选一个 region 的 start 作为 W；N 可选更多。第一个 region 无更早 warmup。这些 marker 策略有功能测试，但尚未验证目标 EMU 上的 cache/predictor warmup 效果或采样性能误差。

可重复的代码测试（启用真实 SimPoint 集成）：

```bash
LOOPPOINT_SIMPOINT_BIN=/path/to/simpoint \
PYTHONPATH=scripts/checkpoint \
python3 -m unittest discover -s scripts/checkpoint/tests -v
```

程序类型和采样方法可通过可选 context 声明。中端只对不合理/未确认的组合给 warning，继续 clustering，不要求确认：

```bash
python3 scripts/checkpoint/looppoint_middle.py \
  --profile /path/to/frontend/looppoint-regions.jsonl \
  --simpoint-bin /path/to/simpoint \
  --output-dir /path/to/new-middle-output \
  --sampling-context /path/to/sampling-context.json
```

context 字段、程序类型定义和 warning 规则见[公共接口设计第 3.4–3.5 节](sampling-frontend-middle-contract.md)。警告保存为 `compatibility-report.json` 并写入 manifest。此入口目前仍执行双 hart LoopPoint adapter；声明方法不会自动切换 parser 或 checkpoint backend。数据损坏和工具执行失败仍按实际错误处理。

## LoopPoint 2022 / Intel Pin 源码分析

论文流程、Pin/PinPlay/DCFG/flow-control 分工、过滤如何插桩生效、per-thread BBV 到 PC-count region 的完整源码链路，以及与当前 QEMU 移植的差异，见[源码实现分析报告](looppoint-2022-pin-implementation.md)。

## Design

The implementation follows the official gem5 split between analysis and
checkpoint triggering:

1. QEMU runs a discovery profile and records taken backedges, target loop
   headers, per-iteration work, and coarse instruction categories per hart.
   The selector keeps repeated loop candidates with compute evidence and rejects
   the spin-loop class described below. Iteration-work spread is reported for
   review, not used as a cutoff. A second profile uses only those selected
   backedges as region boundaries; normal regions begin/end at loop headers
   after the global effective-work threshold, with a final partial region
   allowed at workload exit. The second pass must reproduce the selected
   markers' per-hart `(PC,count)` sequences.
2. Discovery also records the dynamic PC set observed inside each candidate
   loop. A conservative spin heuristic classifies repeated loops containing
   load/atomic activity but no recognized compute or non-atomic side effect.
   Their body PCs are excluded from effective work and the clustering BBV in
   the second pass. Raw work and raw BBV are retained beside filtered values;
   explicit `--exclude-range` remains available for known runtime/synchronizer
   code. The heuristic is auditable but not semantic proof of synchronization.
3. Each region records per-hart work and sparse per-hart BBVs keyed by hart and
   basic-block-ending control PC. Per-hart coordinates are concatenated for
   clustering. SimPoint is used only as the K-means/BIC engine. This pipeline fixes
   `-dim 100`, `-maxK 50`, five initialization seeds, 1000 iterations, and
   deterministic `seedkm=123456`, `seedproj=654321`. The SimPoint region ID is
   mapped back to its profile record; cluster weights are retained and the
   centroid-nearest representative is the selected region produced by
   SimPoint. The middle stage also saves all labels and computes filtered-work
   weights and multipliers from actual cluster membership.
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

The selector is a two-pass dynamic-loop approximation, not a static DCFG
natural-loop proof. Repeated markers and matching discovery/final marker sets
are evidence of repeatability for that run pair, not a guarantee across inputs
or host schedules. It does not have PinPlay constrained replay or equal-thread
progress control, and its instruction categorizer is deliberately
conservative. It works best for fixed-thread, repeatable workloads with
regular loops; dynamic work stealing and schedule-sensitive task programs are
not established. QEMU callbacks are pre-instruction functional callbacks, not
gem5 committed-instruction probes. SimPoint itself is not the incompatibility:
it is applied after the selected-loop regions and per-hart features are built.

## Preconditions

- Exactly two RISC-V harts, QEMU system emulation, and MTTCG (`thread=multi`).
- Fixed/static thread-to-hart placement and repeatable workload execution.
  Dynamic work stealing and nondeterministic task placement are unsupported.
- Correct app and marker ranges for the exact binary. Known runtime/synchronizer
  ranges can additionally be supplied with repeatable `--exclude-range`.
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
target TSV, GCPT files, and marker sidecars. Discovery artifacts are stored in
`profiling-0/<workload>/discovery/` and include
`looppoint-loops.jsonl` and `looppoint-loop-bodies.jsonl`; the selected marker
and spin-work PC lists are saved for audit. The profile report records raw and
filtered work/BBV totals, selected loop descriptors, and work-spread diagnostics.
Target TSV columns are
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
compatibility, cache warmup, or performance accuracy. The dynamic selector is
not a DCFG implementation and its spin classifier can miss or misclassify
unusual synchronization loops; inspect the emitted discovery report. The recorded `lu_ncb`
trial is partial: the profile was externally truncated at 220 regions and has
no complete footer, so it is rejected by the current pipeline and is not valid
coverage or accuracy evidence. Its previously generated checkpoints are
historical artifacts, not proof that a complete LoopPoint run passed.

## QEMU checkpoint 功能验收

先在 QEMU 跑通中端 → 全部代表 GCPT → 恢复完成，可使用
[`verify_looppoint_lock_qemu.py`](../../scripts/checkpoint/verify_looppoint_lock_qemu.py)。
当前 runner 专用于 dual-hart lock fixture；完整命令、检查项和证据边界见
[QEMU checkpoint 验证](qemu-checkpoint-verification.md)。
