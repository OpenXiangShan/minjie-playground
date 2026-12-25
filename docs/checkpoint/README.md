# Checkpoint Scripts

运行、测试与审计命令的统一入口见 [LoopPoint 运行与测试命令手册](looppoint-run-and-test.md)。

This directory generates checkpoints from GCPT-bootable bin files.

For the experimental LoopPoint path, address-range requirements, and current
two-hart limitations, see [looppoint.md](looppoint.md).
For the Chinese stage design, data-format contracts, implementation status,
and verification gates, see [looppoint-gem5-design.md](looppoint-gem5-design.md).

Inputs can be:
- A single bin file
- A directory containing multiple bin files

In multi-bin mode, all workloads are collected into one archive. The default
stage directories are:
- `profiling`
- `cluster`
- `checkpoint`
- `logs`
- `metadata`
- `json`

## Flow Stages

The scripts under `scripts/checkpoint/` are organized by stage:

- `generate_checkpoint.py`
  Main entry point. It detects the input type, dispatches workloads, handles
  resume mode, and aggregates metadata.
- `step_profiling.py`
  Generates BBV files.
- `step_cluster.py`
  Runs SimPoint clustering.
- `step_checkpoint.py`
  Generates checkpoints from cluster points and validates the outputs.
- `step_metadata.py`
  Generates `json/*.json` and `checkpoint/checkpoint.lst`.
  The main entry point also manages archive/stage paths and validates
  `NEMU_HOME` and runtime tools.

## GitHub Action

Use the repository `Checkpoint` workflow for CI runs.

Common inputs:
- `input_path`
  Required. It can be a single bin file or a directory.
- `name`
  Single-file mode only. Overrides the workload name.
- `archive_id`
  Optional. Specifies the output directory name, or points to an existing
  archive when resuming.
- `output_base`
  GitHub Actions only. Specifies the CI output root. The default is
  `/nfs/home/share/<runner-username>/checkpoint-trigger`.
- `interval`
  Checkpoint interval. The default is `20000000`.
- `max_k`
  Optional. Overrides SimPoint `-maxK`. The effective value is
  `max(built-in workload default, user input)`.
- `max_workers`
  Maximum number of parallel workloads in directory mode. The default is `3`.
- `nemu`
  Optional. The default is `riscv64-xs-cpt_defconfig`.
  Values ending with `_defconfig` clone and build upstream NEMU in the CI
  workspace. Other values are treated as existing NEMU paths and are validated
  before use.
- `resume_after`
  Optional. Supported values are `profiling`, `cluster`, and `auto`.

See [checkpoint-parameters.md](./checkpoint-parameters.md) for full parameter
semantics and environment requirements.

The GitHub Actions workflow currently runs single-core checkpoints only.
Multi-hart runs using `--copies > 1` are supported through local usage.

The workflow timeout is currently 28 days.

## Local Usage

Prepare a built NEMU and set `NEMU_HOME`:

```bash
export NEMU_HOME=/path/to/NEMU
```

Required environment and tools:
- `NEMU_HOME` is set
- `$NEMU_HOME/build/riscv64-nemu-interpreter` exists
- `$NEMU_HOME/resource/simpoint/simpoint_repo/bin/simpoint` exists

When `--copies` is greater than `1`, profiling and checkpoint generation run
with QEMU. Set `QEMU_HOME` and make sure these files exist:

- `$QEMU_HOME/build/qemu-system-riscv64`
- `$QEMU_HOME/build/contrib/plugins/libprofilingv2.so`

Single bin:

```bash
python3 scripts/checkpoint/generate_checkpoint.py \
  --input-path /path/to/demo.fw_payload.bin \
  --name demo \
  --archive-id demo-checkpoint
```

Multiple bins:

```bash
python3 scripts/checkpoint/generate_checkpoint.py \
  --input-path /path/to/bin-directory \
  --interval 20000000 \
  --copies 32 \
  --qemu-memory 64G \
  --max-k 40 \
  --max-workers 3
```

Multi-hart checkpoint from an existing GCPT bin:

```bash
python3 scripts/checkpoint/generate_checkpoint.py \
  --input-path /path/to/multihart.gcpt.bin \
  --name demo \
  --copies 2 \
  --archive-id demo-multihart-checkpoint
```

`--copies` records the hart count encoded in the GCPT bin. Values above `1`
automatically use QEMU for profiling and checkpoint generation with
`-smp <copies>`. The value must match the enabled CPU count in the embedded
workload DTB; a mismatch is rejected before a runtime stage starts.

When `--qemu-memory` is omitted, the script derives QEMU's `-m` value from the
workload DTB. Pass `--qemu-memory` to override the detected value.

Resume:

```bash
python3 scripts/checkpoint/generate_checkpoint.py \
  --input-path /path/to/bin-directory \
  --archive-id 2026-05-17-12-00-00_bin-directory \
  --resume-after auto
```

## Naming Rules

- In single-file mode, when `--name` is not provided, the workload name is
  derived from the file name by removing known suffixes.
- In directory mode, workload names are derived by detecting the common suffix
  shared by all file names.
- The default archive name in single-file mode is `<timestamp>_<workload>`.
- The default archive name in directory mode is `<timestamp>_<input-directory>`.
- The main built-in suffixes are `.fw_payload.bin` and `.bin`.

Examples:
- `gcc_166.fw_payload.bin` -> `gcc_166`
- `astar_biglakes.bin` -> `astar_biglakes`

## Output Layout

When `generate_checkpoint.py` is run locally, the default output root is the
repository-local `archive/` directory.

The GitHub Actions default output root is
`/nfs/home/share/<runner-username>/checkpoint-trigger/`.

When `output_base` is provided to the workflow, outputs are written under that
directory instead.

Example archive:

```text
/nfs/home/share/alice/checkpoint-trigger/2026-05-17-12-00-00_spec-bins/
├── checkpoint/
├── cluster/
├── json/
├── logs/
├── metadata/
└── profiling/
```

Directory contents:
- `metadata/`
  Stores the batch request and per-workload request records.
- `json/`
  Stores per-workload JSON files and:
  - `checkpoints_all.json`
  - `checkpoints_cov0.3.json`
- `checkpoint/checkpoint.lst`
  Aggregated checkpoint list.

## GCPT Patch

If checkpoint generation gets stuck immediately, the GCPT input is likely
invalid and a correct `gcpt.bin` should be generated again.

`scripts/checkpoint/replace_checkpoint_prefix.py` replaces the GCPT prefix in
existing checkpoint files in batches. It recursively processes `*.gz` and
`*.zstd` files under a checkpoint directory, detects gzip or Zstandard from
the file contents rather than the suffix, replaces the beginning of each
decompressed payload with the specified `gcpt.bin`, recompresses the result
into a new output directory, and preserves relative paths.

Requirements:
- The `zstd` command must be available in `PATH` when any input is
  Zstandard-compressed. Gzip inputs use Python's standard library.
- `--gcpt-bin` points to the new `gcpt.bin`.
- `--checkpoint-dir` points to the generated checkpoint directory.
- `--output-dir` points to the new output directory. It must not be the same as
  the source directory or be located inside the source directory.

Example:

```bash
python3 scripts/checkpoint/replace_checkpoint_prefix.py \
  --gcpt-bin /path/to/gcpt.bin \
  --checkpoint-dir /path/to/archive/checkpoint \
  --output-dir /path/to/archive/checkpoint-gcpt-patched
```

This script only rewrites compressed checkpoint file contents. It does not
update `json/`, `metadata/`, or `checkpoint/checkpoint.lst`.

多种采样方法的前端/中端目标边界、最终 vector 交接与 adapter 迁移方案，见
[多采样前端与公共中端接口设计](sampling-frontend-middle-contract.md)（设计状态，尚未迁移代码）。

中端 → GCPT → QEMU 恢复的可重复功能验收，见
[QEMU checkpoint 验证](qemu-checkpoint-verification.md)。

LoopPoint 2022 与 Intel Pin/PinPlay 的实现链路、过滤/插桩源码分析和与当前 QEMU 的差异，见
[LoopPoint 2022 + Pin 实现流程分析](looppoint-2022-pin-implementation.md)。
该分析同时区分论文时代源码与后续公开仓库版本，并列出来源 commit 和源码相对路径。
