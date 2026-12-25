# 在 QEMU 验证中端与多核 Checkpoint

运行、测试与审计命令的统一入口见 [LoopPoint 运行与测试命令手册](looppoint-run-and-test.md)。

日期：2026-11-15。

## 验证目标与范围

在移植新的前端期间，可以先验证现有完整 profile 能否通过中端生成代表点，再用 QEMU backend 保存和恢复全部 checkpoint。当前可重复的验收 runner 是 [`verify_looppoint_lock_qemu.py`](../../scripts/checkpoint/verify_looppoint_lock_qemu.py)。

该 runner 专用于现有 dual-hart shared-lock fixture 和 legacy GCPT 布局，不是任意 workload 的通用判分器。它复用外部已完成的 profile，不重新验证前端的 loop discovery，也不验证通用 vector 公共接口、Linux/device、XiangShan EMU 或性能精度。

## 实际流程

1. 在全新输出目录归档 workload binary/ELF 和 restorer，记录输入 hash。
2. QEMU 从头执行 fixture，要求实际输出 `LOCK_FIXTURE_PASS ... result=42 ...` 和 `HIT GOOD TRAP`。
3. 中端消费完整 profile，实际运行 SimPoint，生成 labels、representative metadata 和 target TSV。
4. QEMU 按真实 target 生成全部 GCPT，检查预期与实际文件集合完全一致，并逐点检查 marker sidecar。
5. 解压 RAM snapshot，检查两个 hart 的 PC、privilege、register canary，以及 lock、waiting、共享结果和 owner 进度。
6. 逐份 GCPT 用 QEMU + LibCheckpoint 恢复，要求本轮对应日志输出 guest PASS 和 GOOD TRAP；相同 W 的代表点可复用同一 GCPT，但逐代表 marker 仍校验。
7. 故意破坏一个 checkpoint 中 hart 1 的 s2，要求 guest 输出 FAIL 和 BAD TRAP 99，证明恢复状态检查能发现损坏。

默认每条命令 timeout 为 30 秒。**触发 timeout 即失败，不接受部分输出，也不把超时当作正常退出。**恢复到程序正常结束是功能验收方式，不是执行 W/S/E 的性能测量。

## 复跑命令

在 Minjie 工作树下运行；`output-dir` 必须是全新目录：

```bash
LP_WORK=/nfs/home/zhengzhongqiang/WorkL3Prefetch

python3 scripts/checkpoint/verify_looppoint_lock_qemu.py \
  --qemu "$LP_WORK/qemu-build-looppoint/qemu-system-riscv64" \
  --simpoint-bin "$LP_WORK/simpoint-looppoint-validation/bin/simpoint" \
  --restorer "$LP_WORK/looppoint-experiments/20261115-middle-validation/owner-scoped/restorer-prefix.bin" \
  --workload-bin "$LP_WORK/looppoint-experiments/20261115-looppoint-final-gate/lock.bin" \
  --workload-elf "$LP_WORK/looppoint-experiments/20261115-looppoint-final-gate/lock.elf" \
  --profile "$LP_WORK/looppoint-experiments/20261115-middle-validation/owner-scoped/final-profile/looppoint-regions.jsonl" \
  --output-dir "$LP_WORK/looppoint-experiments/qemu-verify-next" \
  --timeout 30
```

依赖现有 RISC-V `nm`、`zstd`、双 hart QEMU、匹配的 LibCheckpoint restorer 和真实 SimPoint。输出目录每条命令均记录 `.command.json`、`.status.json`、`.out` 和 `.err`；重复日志名或已有输出目录会拒绝覆盖，防止把旧轮次输出当作本轮证据。

## 本轮新执行结果

结果目录：`looppoint-experiments/20261115-qemu-middle-backend-fresh/`。

| 项目 | 新执行结果 |
|---|---|
| 输入 | 复用之前自然结束的 1000-region profile；本轮不重新运行前端 |
| Baseline | 从头执行到正常结束，PASS + GOOD TRAP |
| 中端 | 当前代码重新运行真实 SimPoint，选择 2 个 representatives |
| GCPT | 全部 2 个 target 均生成并精确匹配 sidecar |
| Restore | 2/2 正常完成；检查两个 hart 状态和共享锁现场 |
| Guest 共享结果 | 保存时为 41；恢复后 guest 断言为 42，与 baseline 相同 |
| 负向测试 | hart 1 的 s2 损坏后产生 LOCK_FIXTURE_FAIL + BAD TRAP 99 |
| 超时 | 所有本轮实际命令均未触发 timeout |
| 耗时 | runner 约 1.96 秒，属于小型 fixture 的功能执行，不是 detailed simulation 的加速比 |
| 代码回归 | 50/50 测试通过，包括真实 SimPoint 和本轮 verifier 的日志/超时/失败负向测试 |

旧实验脚本曾在执行 `verified-real-restore-*` 后读取 `real-restore-*` 的日志，有使用旧结果的风险。该路径已修正，旧证据不重写；本轮结论使用全新目录内的命令和对应输出。新 runner 的回归测试明确验证“旧日志成功但本轮没有完成”必须判失败。

中端/后端可以据此标为 **shared-lock fixture 的 QEMU 功能链路通过**。后续接入用户的新前端或复杂 workload 时，需要对应程序的正常输出校验与实际状态验证，不能沿用本 fixture 的硬编码内存布局直接宣称通过。
