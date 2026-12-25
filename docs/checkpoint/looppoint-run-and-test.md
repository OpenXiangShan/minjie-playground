# LoopPoint 中端与 QEMU Checkpoint 运行、测试命令

更新日期：2026-11-15。

本页汇总当前工作树可执行的命令。中文说明保留关键 English 术语，所有相对路径均以 Minjie 仓库根目录为基准。

## 1. 路径与依赖

在同一个 Bash session 中先执行本节，再选择后续需要的步骤。`LP_RUN` 加入时间和 shell PID，供一键 runner 创建全新目录；不要提前创建 `LP_RUN` 本身。

```bash
set -euo pipefail

LP_WORK=/nfs/home/zhengzhongqiang/WorkL3Prefetch
LP_REPO="$LP_WORK/minjie-playground-looppoint"
LP_QEMU="$LP_WORK/qemu-build-looppoint/qemu-system-riscv64"
LP_SIMPOINT="$LP_WORK/simpoint-looppoint-validation/bin/simpoint"
LP_RESTORER="$LP_WORK/looppoint-experiments/20261115-middle-validation/owner-scoped/restorer-prefix.bin"
LP_GUEST_BIN="$LP_WORK/looppoint-experiments/20261115-looppoint-final-gate/lock.bin"
LP_GUEST_ELF="$LP_WORK/looppoint-experiments/20261115-looppoint-final-gate/lock.elf"
LP_PROFILE="$LP_WORK/looppoint-experiments/20261115-middle-validation/owner-scoped/final-profile/looppoint-regions.jsonl"
LP_RUN="$LP_WORK/looppoint-experiments/qemu-check-$(date +%Y%m%d-%H%M%S)-$$"
LP_MANUAL="${LP_RUN}-manual"
LP_CHECKS="${LP_RUN}-checks"
LP_EVIDENCE="$LP_WORK/looppoint-experiments/20261115-qemu-middle-backend-fresh"

cd "$LP_REPO"
test -x "$LP_QEMU"
test -x "$LP_SIMPOINT"
test -f "$LP_RESTORER"
test -f "$LP_GUEST_BIN"
test -f "$LP_GUEST_ELF"
test -f "$LP_PROFILE"
command -v python3
command -v zstd
command -v riscv64-linux-gnu-nm
```

| 路径/工具 | 用途与范围 |
|---|---|
| `LP_PROFILE` | 已自然结束的 1000-region profile，来自 owner-loop marker 范围受控的双 hart lock fixture；本页不重新生成前端 profile |
| `LP_GUEST_BIN` / `LP_GUEST_ELF` | 同一 fixture 的可启动 binary 和用于解析状态地址的 ELF，必须成对匹配 |
| `LP_QEMU` | 带 LoopPoint checkpoint backend 的香山 QEMU；使用两个 hart 和 MTTCG |
| `LP_RESTORER` | 与当前 GCPT 格式匹配的 dual-core LibCheckpoint prefix，已按本 QEMU 的 UART 地址配置 |
| `LP_SIMPOINT` | 实际 clustering executable；独立中端不要求 `NEMU_HOME` |
| `LP_EVIDENCE` | 已归档的历史验收目录，只用于第 8 节复核，不作为新运行输出 |

如果接入新前端，可替换 profile 路径；但一键 lock runner 仍只适用于本 fixture。更换 workload 时需要该程序自己的输出/状态校验，不能直接套用 lock fixture 的判定规则。

## 2. 可选：重新编译 QEMU

已有可用 binary 时可跳过。本命令针对已经配置好的 build directory，不执行首次 configure：

```bash
ninja -C "$LP_WORK/qemu-build-looppoint" -j8 \
  qemu-system-riscv64 contrib/plugins/liblooppoint.so
```

成功条件是退出码 0。若需要重新构建 LibCheckpoint，请参考 QEMU checkout 的 `tests/looppoint/README.md`；必须使用匹配的 dual-core 格式和 UART 配置。不能把任意 `gcpt.bin` 直接替换为本页的 prefix。

## 3. 程序类型与采样方法：只警告，不终止

创建本轮独立目录和 context 文件：

```bash
mkdir -p "$LP_MANUAL"
cat > "$LP_MANUAL/sampling-context.json" <<'JSON'
{
  "program_type": "single_program_multithread",
  "sampling_method": "looppoint",
  "parallel_structure": "regular_loops",
  "execution": {
    "harts": 2,
    "total_threads": 2,
    "fixed_thread_binding": true
  },
  "properties": {
    "stable_work_markers": true,
    "global_barriers": false,
    "dynamic_task_scheduling": false
  },
  "feature_policy": {"thread_identity": "hart"}
}
JSON

python3 scripts/checkpoint/sampling_compatibility.py \
  --input "$LP_MANUAL/sampling-context.json" \
  --output "$LP_MANUAL/compatibility-report.json"
```

`compatibility-report.json` 的 `decision` 为 `continue`。即使有适用性 warning，此 checker 也返回 0；程序类型/方法定义与规则见[公共接口设计](sampling-frontend-middle-contract.md)。这只是声明检查，不能证明前端算法或采样精度正确。

## 4. 单独运行中端

以下命令消费已有完整 profile，不运行旧 selector，也不再次过滤 BBV。`LP_MANUAL/middle` 必须不存在或为空：

```bash
python3 scripts/checkpoint/looppoint_middle.py \
  --profile "$LP_PROFILE" \
  --simpoint-bin "$LP_SIMPOINT" \
  --output-dir "$LP_MANUAL/middle" \
  --warmup-regions 1 \
  --sampling-context "$LP_MANUAL/sampling-context.json"
```

不使用 advisory context 时可删除最后一行。`warmup-regions=0` 从 S 保存，默认 1 选前一个 region 的 start 作为 W；首个 region 没有更早 warmup。该参数定义 marker，不证明 warmup 充分。

| 输出 | 检查内容 |
|---|---|
| `looppoint-middle-manifest.json` | `status=complete`、SimPoint return code、实际命令/参数与 hash |
| `simpoint_bbv.gz` / `feature-map.json` | 当前已实现接口仍由中端编码；前端直接提供最终 vector 的公共接口尚未迁移 |
| `simpoints0` / `weights0` / `labels0` | 代表点、原始数量权重和全部 region labels |
| `looppoint.json` | work weight、cluster work、multiplier、W/S/E 和 `checkpoint_region` |
| `looppoint.targets.tsv` | 去重后的 checkpoint 触发点 |
| `cluster.out.log` / `cluster.err.log` | 实际 SimPoint 执行日志 |
| `compatibility-report.json` | 本次 context 的非阻断警告 |

检查 manifest 中聚类前后的 BBV hash，并显示代表点数：

```bash
python3 - "$LP_MANUAL/middle/looppoint-middle-manifest.json" <<'PY'
import json
import sys
with open(sys.argv[1]) as handle:
    m = json.load(handle)
assert m['status'] == 'complete'
assert m['simpoint_returncode'] == 0
assert m['bbv_sha256_before'] == m['bbv_sha256_after_cluster'] == m['bbv_sha256_after']
print('representatives:', m['representative_count'])
print('checkpoint targets:', m['checkpoint_target_count'])
print('BBV hash unchanged:', m['bbv_sha256_after'])
PY
```

## 5. 一键验证中端 → GCPT → QEMU 恢复

推荐用本命令验收；它自行重新运行中端，不依赖第 4 节的输出。`LP_RUN` 必须是全新目录：

```bash
python3 scripts/checkpoint/verify_looppoint_lock_qemu.py \
  --qemu "$LP_QEMU" \
  --simpoint-bin "$LP_SIMPOINT" \
  --restorer "$LP_RESTORER" \
  --workload-bin "$LP_GUEST_BIN" \
  --workload-elf "$LP_GUEST_ELF" \
  --profile "$LP_PROFILE" \
  --output-dir "$LP_RUN" \
  --timeout 30
```

本 runner 自动执行 baseline、真实 SimPoint、全部代表 GCPT 生成、marker/state 检查、逐份恢复，以及 hart 1 寄存器损坏 negative control。所有步骤使用同轮日志。对本 fixture，正常运行要求同时出现：

```text
LOCK_FIXTURE_PASS owner=1 waiter=1 result=42 iterations=200000
Hit GOOD TRAP
```

负向恢复要求出现 `LOCK_FIXTURE_FAIL` 和 `Hit BAD TRAP 99`；这是预期的损坏检测结果，不能误当作正常 checkpoint 恢复通过。正常执行中的 BAD TRAP、非零工具退出码和 timeout 都会使验收失败。

输出目录中的 `result.json` 记录检查结果、路径、hash、耗时和每份 snapshot；每条 QEMU 命令对应 `.command.json`、`.status.json`、`.out`、`.err`。本轮历史结果为 2 个 representatives、2 份 checkpoint 均恢复完成；更换输入后不要硬编码预期个数。

## 6. 手工运行底层 QEMU 命令

本节用于理解或定位各步骤，要求已完成第 3–4 节；只手工执行这些命令不等于完成一键 runner 的全部状态检查。`timeout 30s` 若返回 124 视为失败；不得继续接受部分结果。第 1 节的 `set -euo pipefail` 会阻止普通命令失败后继续执行。

### 6.1 从头运行 baseline

```bash
timeout 30s "$LP_QEMU" \
  -m 64M -smp 2 -cpu rv64,v=false,h=false,smstateen=true \
  -nographic -monitor none -accel tcg,thread=multi \
  -M nemu -bios "$LP_GUEST_BIN" \
  > "$LP_MANUAL/baseline.out" 2> "$LP_MANUAL/baseline.err"
```

检查本次 `baseline.out` 的 PASS 与 GOOD TRAP，且没有 BAD TRAP。

### 6.2 按中端 target 生成 GCPT

```bash
timeout 30s "$LP_QEMU" \
  -m 64M -smp 2 -cpu rv64,v=false,h=false,smstateen=true \
  -nographic -monitor none -accel tcg,thread=multi \
  -M "nemu,workload=lock,output-base-dir=$LP_MANUAL,config-name=cpt,checkpoint-mode=LoopPointCheckpoint,looppoint-targets=$LP_MANUAL/middle/looppoint.targets.tsv" \
  -bios "$LP_GUEST_BIN" \
  > "$LP_MANUAL/generate.out" 2> "$LP_MANUAL/generate.err"
```

产物为 `LP_MANUAL/cpt/lock/<checkpoint_region>/_<checkpoint_region>_1.zstd` 和相邻 `.markers.json`。以 metadata 的 `checkpoint_region` 查找快照；它不一定等于 representative ID。该步骤到所选触发点保存即可结束，不要求从这里再运行到 benchmark 结束。

### 6.3 恢复一个 checkpoint 到正常结束

以下从 metadata 选择第一份实际 GCPT，避免将 region ID 固定为 0：

```bash
LP_CPT_ID="$(python3 - "$LP_MANUAL/middle/looppoint.json" <<'PY'
import json
import sys
with open(sys.argv[1]) as handle:
    metadata = json.load(handle)
print(next(iter(metadata.values()))['checkpoint_region'])
PY
)"
LP_CPT="$LP_MANUAL/cpt/lock/$LP_CPT_ID/_${LP_CPT_ID}_1.zstd"

timeout 30s "$LP_QEMU" \
  -m 64M -smp 2 -cpu rv64,v=false,h=false,smstateen=true \
  -nographic -monitor none -accel tcg,thread=multi \
  -M "nemu,checkpoint=$LP_CPT,gcpt-restore=$LP_RESTORER" \
  > "$LP_MANUAL/restore-$LP_CPT_ID.out" 2> "$LP_MANUAL/restore-$LP_CPT_ID.err"
```

本 fixture 的恢复日志应出现与 baseline 相同的 PASS 和最终共享结果。要验收全部 targets、hart 状态和负向损坏检测，应执行第 5 节的一键 runner，而不是只恢复这一份。

## 7. 测试命令

### 7.1 Python 全部回归，含真实 SimPoint 集成

```bash
mkdir -p "$LP_CHECKS"
LOOPPOINT_SIMPOINT_BIN="$LP_SIMPOINT" \
PYTHONPATH=scripts/checkpoint \
python3 -W error::ResourceWarning -m unittest discover \
  -s scripts/checkpoint/tests -v \
  2>&1 | tee "$LP_CHECKS/python-tests.log"
```

`LOOPPOINT_SIMPOINT_BIN` 会启用真实工具集成测试；不设置时对应测试会 skipped，不能把 skipped 当作真实 SimPoint 已验证。本轮已有记录是 50/50 通过；未来增加测试后以实际执行数量为准。

### 7.2 分项定位

```bash
PYTHONPATH=scripts/checkpoint python3 -m unittest discover \
  -s scripts/checkpoint/tests -p test_looppoint_metadata.py -v

LOOPPOINT_SIMPOINT_BIN="$LP_SIMPOINT" \
PYTHONPATH=scripts/checkpoint python3 -m unittest discover \
  -s scripts/checkpoint/tests -p test_looppoint_middle.py -v

PYTHONPATH=scripts/checkpoint python3 -m unittest discover \
  -s scripts/checkpoint/tests -p test_looppoint_stage.py -v

PYTHONPATH=scripts/checkpoint python3 -m unittest discover \
  -s scripts/checkpoint/tests -p test_sampling_compatibility.py -v

PYTHONPATH=scripts/checkpoint python3 -m unittest discover \
  -s scripts/checkpoint/tests -p test_qemu_lock_verify.py -v
```

最后一组检查旧日志不能替代本轮输出、timeout/非零退出不能算通过，以及 BAD TRAP 必须覆盖文本中的成功标记；它不是 QEMU 集成执行，真实 QEMU 检查仍需第 5 节。

### 7.3 QEMU region-accounting C 单元测试

需要本机 `cc`、`pkg-config` 和 GLib 开发依赖；不运行 guest：

```bash
mkdir -p "$LP_CHECKS"
cc -std=c11 -Wall -Wextra \
  -I "$LP_WORK/qemu-looppoint/include" \
  "$LP_WORK/qemu-looppoint/tests/looppoint/test-core.c" \
  $(pkg-config --cflags --libs glib-2.0) \
  -o "$LP_CHECKS/looppoint-core-tests"

"$LP_CHECKS/looppoint-core-tests" \
  2>&1 | tee "$LP_CHECKS/qemu-core-tests.log"
```

### 7.4 Python 语法与 diff 格式

```bash
python3 -m py_compile \
  scripts/checkpoint/looppoint_middle.py \
  scripts/checkpoint/looppoint_metadata.py \
  scripts/checkpoint/sampling_compatibility.py \
  scripts/checkpoint/step_looppoint.py \
  scripts/checkpoint/verify_looppoint_lock_qemu.py

git diff --check
```

这些检查不能替代 guest 恢复、真实 clustering 或采样性能验证。

## 8. 查看和复核已归档的本轮结果

以下命令针对历史 `LP_EVIDENCE` 目录，不重新生成 checkpoint，也不验证新的 `LP_RUN`。其中 `audit.py` 是该次实验随附的审计脚本，检查实际日志、GCPT 字节、sidecar、hash 和当时的测试记录：

```bash
python3 "$LP_EVIDENCE/audit.py"
python3 -m json.tool "$LP_EVIDENCE/result.json"
python3 -m json.tool "$LP_EVIDENCE/audit-result.json"
python3 -m json.tool "$LP_EVIDENCE/generate.command.json"
python3 -m json.tool "$LP_EVIDENCE/restore-0.command.json"

rg -n 'LOCK_FIXTURE_|GOOD TRAP|BAD TRAP' \
  "$LP_EVIDENCE/baseline.out" \
  "$LP_EVIDENCE/restore-0.out" \
  "$LP_EVIDENCE/restore-999.out" \
  "$LP_EVIDENCE/negative-corrupt-register.out"
```

原始命令 JSON 是该轮实际执行参数的依据。查看 `.status.json` 的 return code、timeout 和对应输出路径；不能只看 `result.json` 中自报的 pass。

## 9. 当前能力边界

上述运行与测试确认的是当前 dual-hart shared-lock fixture 的中端/GCPT/QEMU 功能链路。它不证明用户新前端的区域选择已经正确，不证明任意 OS/device 状态均可恢复，也没有执行 XiangShan EMU 的 W/S/E、cache warmup 或完整 workload 的加权性能误差评估。

程序类型/方法 advisory 的 warning 不终止处理；文件损坏、数据错配、工具失败、错误恢复或 timeout 是另一类实际错误。通用的“前端最终 vector → 公共中端”接口仍按[接口设计](sampling-frontend-middle-contract.md)继续迁移，当前命令不能伪装成已支持任意采样方法。
