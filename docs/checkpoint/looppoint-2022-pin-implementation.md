# LoopPoint 2022 与 Intel Pin/PinPlay 源码实现分析

更新日期：2026-11-16

## 1. 先给结论

LoopPoint 2022 不是“Intel Pin 自动识别任意同步代码，再自动切片”的单一算法。论文实验的可复现流程由多个工具和阶段组成：PinPoints/PinPlay 生成可重放的多线程 Pinball；Intel DCFG 工具生成动态控制流信息；GlobalLoopPoint Pin tool 读取 DCFG、按显式规则过滤统计、采集 BBV 并识别 loop-entry marker；PinPlay flow-control 约束 profiling replay 的线程推进；NUS 脚本拼接线程向量并运行 SimPoint；最后把代表 slice 转为 PC-count region，交给 Sniper 测量和外推。

针对最常被问到的同步过滤，准确结论是：

- 论文实验排除已知同步库（如 `libgomp.so.1`、`libiomp5.so`）的统计；Pin 利用 Trace → Routine → Section → Image 元数据，按 image 名称匹配配置。
- 工具代码支持按 routine 名称过滤，也支持显式 spin-start/spin-end SSC marker；这些机制仍要求用户提供规则或 marker。
- `GlobalTrace()` 先安装 raw/unfiltered BBL 指令计数，再做 filter 判断。命中排除规则时，不再给该 Trace 插入有效 slice timer/BBV 统计；原应用指令仍照常执行。
- DCFG 帮忙发现 loop 与 loop-entry candidate；它不等于通用同步语义识别器。
- flow-control 是 profiling replay 时控制各线程推进的机制；它不是过滤器，也不是最终 unconstrained 性能测量。

因此，“自动化过滤”准确含义是**Pin 自动把用户配置的 module/routine/SSC 规则映射到当前 Trace，并采用对应统计路径**，不是工具自动理解任意代码正在等哪把锁。

## 2. 版本和证据边界

本分析锁定论文发表同期可检索的源码版本，避免把后来主分支的功能倒推为 2022 年论文实现。

| 证据 | 锁定版本 | 本地源文件快照 |
|---|---|---|
| HPCA 2022 论文 | Alen Sabu et al., “LoopPoint: Checkpoint-driven Sampled Simulation for Multi-threaded Applications,” HPCA 2022, pp. 604–618, DOI `10.1109/HPCA53966.2022.00027` | 本工作区既有 `looppoint_hpca2022.pdf`，并已抽取文本核对关键论述 |
| NUS artifact/workflow | `nus-comparch/looppoint`, paper-era commit `d0e2e27da9979dea5890226e8bf2f44036ab8d26`, 2021-12-15 | `run-looppoint.py`、`tools/pinplay/scripts/pcregions.py`、README、helper |
| Intel PinPlay GlobalLoopPoint | `intel/pinplay-tools`, paper-era commit `2168daa362445ddb66599746a4f0e50c09f1c6f7`, 2022-03-11 | `GlobalLoopPoint/Drivers/FlowControlLoopPoint/*`、`Profiler/DCFG/*` |

完整文件来源和 SHA-256 清单保存在本地研究证据目录：`/nfs/home/zhengzhongqiang/WorkL3Prefetch/looppoint-reference-analysis-20261115/source-manifest.json`。NUS 与 Intel 仓库当前主分支都晚于论文；本报告有关“2022 年实现了什么”的结论优先基于上表的 paper-era revisions。源码实现细节属于 source audit；论文方法和实验假设以论文正文为准。

## 3. 端到端工作流

```text
应用 binary + input + thread configuration
    |
    v
PinPoints / PinPlay：whole-program 多线程 record
    |  fat pinball，保留可重放的应用执行与线程状态
    v
Pinball replay + DCFG tool
    |  DCFG JSON：动态 BB、控制流 edge、loop 信息和执行计数
    v
Pinball replay + GlobalLoopPoint pintool
    |  Trace/BBL filter 与插桩
    |  raw count + filtered work + per-thread/global BBV
    |  达到 slice target 后，在 DCFG worker-loop entry flush vector/marker
    |  flow-control 协调 profiling replay 的线程推进
    v
BBV slices + loop marker/PC-count 信息
    |
    v
gen-concat-vectors：per-thread vector 拼接
    |
    v
PinPoints/SimPoint：projection + K-means/BIC + representative + weights
    |
    v
pcregions.py：代表 slice -> start/end PC-count、warmup 和 multiplier CSV
    |
    v
Sniper：按 PC-count 进入/退出 warmup 和 simulation region，采集性能
    |
    v
按 cluster 覆盖量外推，并和完整 workload 运行比较
```

需要区分两个“PC-count”用途：profiling 先为每个 BBV slice 记录边界 marker；聚类后，region converter 把代表 slice 的 marker 转成仿真 controller 可消费的 start/end PC-count。**region 的边界由 marker 描述，region 测量何时停止则需要 PC-count controller 实际监听 E；只在 metadata 里写 E 不会自动停止模拟。**

## 4. Pin / PinPlay / DCFG 分别做什么

| 组件 | 在该 workflow 中的职责 | 不应误解成 |
|---|---|---|
| Intel Pin | 动态 binary instrumentation API；提供 `TRACE`、`BBL`、`INS`、`RTN`、`IMG` 元数据；允许插入 analysis callback | 不会自行判断某条指令是不是锁等待 |
| PinPlay / PinPoints | 多线程 Pinball record/replay、whole-program 数据与工具编排 | 不是静态源代码分析器；Pinball 是分析 replay 的输入，不是 XiangShan GCPT |
| DCFG 工具/API | 记录/读取该次执行的动态 CFG、BB、edge 计数及 loop 结构 | 不自动具备任意锁的语义 |
| GlobalLoopPoint pintool | 把 DCFG loop、过滤、计数器、BBV 和 marker instrumentation 接起来 | 不只是 `SimPoint` 的别名 |
| NUS artifact Python/tools | 调度 Pinball、DCFG、profile、向量转换、cluster、region CSV、Sniper 测量 | 不是单个 C++ 文件即可复现的完整依赖栈 |
| SimPoint | 对已经产生的 vectors 做 projection/clustering/代表点选择 | 不负责同步过滤或 loop discovery |

论文时代 driver 调用 SDE/Pin 初始化、PinPlay engine、`GLOBALISIMPOINT`、`DCFG_PIN_MANAGER`、`LOOPPOINT` 和 PC-count region controller，再启动 `PIN_StartProgram()`。NUS wrapper 则通过 `pinpoints.py`、`replay.py`、预构建 `global_looppoint.so` 和 DCFG 文件串联阶段。Artifact README 要求外部 Pin/PinPlay/SDE、DCFG API、Sniper/tool binaries。因此论文所说的 Intel 工具链不应简化成“Pin 自动完成全部算法”。

## 5. 先录制 whole-program，再生成 DCFG

### 5.1 Whole-program Pinball

NUS 的 `make_mt_pinball()` 使用 PinPoints `--mode mt` 记录 fat whole-program pinball，并设置主程序起点、线程相关记录选项、syscall tracing 和 PinPlay replay 选项。后面的分析不是直接对一个普通 native run 反复猜线程进度，而是在记录执行上 replay。

Pinball 为后续分析提供可重放的多线程执行状态/路径。它不等于最终性能模拟，也不说明锁代码已经过滤。

### 5.2 DCFG

`gen_dcfg()` 将 Pinball 交给 replay tool，同时启用 DCFG 输出，产出压缩 DCFG JSON。GlobalLoopPoint 再经 DCFG API：

1. 读取 process/image 信息；
2. 遍历 DCFG loop IDs；
3. 查询 loop 的 BB、entry edge、迭代次数、动态指令量等；
4. profile 时把当前 Pin BBL head 地址映射回 DCFG BB/loop ID。

loop-entry 判断在工具代码中基于 DCFG 的 `inner_loop_id`、BB ID 和首指令地址。`main_image_only=1` 会限制 loop marker 来自主 executable。它是一种结构和 image 筛选；“这个 loop 是计算而非等待”的判定还要依赖过滤配置/假设。

DCFG JSON 的生产由所依赖的 Pin/SDE DCFG 工具提供；公开 wrapper 展示了如何调用和消费，不应声称 NUS wrapper 自己实现了完整 DCFG 构造算法。

### 5.3 Artifact 中实际调用的命令形状

下列为 paper-era `run-looppoint.py` 拼接的关键参数，省略 benchmark path、log 和 PinPoints 辅助选项；用于显示阶段和数据依赖，不保证可脱离其 Pin/SDE/Sniper 工具目录直接执行。

```text
# 1) Whole-program multithread recording -> Pinball
pinpoints.py --mode mt --pintool=global_looppoint.so ...

# 2) Replay Pinball to generate DCFG
replay.py --pintool=global_looppoint.so \
  --pintool_options "-dcfg -dcfg:out_base_name <pinball-prefix>" \
  <pinball-prefix>

# 3) Replay with DCFG and profile BBV/PC-count regions
pinpoints.py --global_regions --pccount_regions --mode mt \
  -S <thread_count * 100000000> -b \
  --pintool=global_looppoint.so \
  --replay_options "-global_profile -emit_vectors 0 \
    -filter_exclude_lib libgomp.so.1 \
    -filter_exclude_lib libiomp5.so \
    -looppoint:global_profile \
    -looppoint:dcfg-file <dcfg.json.bz2> \
    -looppoint:main_image_only 1 \
    -looppoint:loop_info <loop-info.txt> \
    -flowcontrol:quantum 1000000 \
    -flowcontrol:maxthreads <thread_count>"

# 4) Concatenate per-thread vectors, then cluster and emit region metadata
gen-concat-vectors <bbv-basename> <thread_count>
pinpoints.py --global_regions --pccount_regions -S <slice_size> \
  --warmup_factor=2 --dimensions=100 --maxk=<K> \
  --simpoint_options="-dim 100 -coveragePct 1.0 -maxK <K>"
```

源码中的 profiler 命令明确把 library exclusion 和 DCFG/marker options 放在 profile replay；flow-control 选项由 NUS wrapper 在其默认 `flowcontrol=True` 时附加。示例省略了 Pinball 目录、config、input 和 PinPoints 辅助参数，不能当成可直接复现实验的完整命令。

## 6. 同步过滤：规则、匹配和运行时计数

### 6.1 三类过滤方式

| 方式 | 规则由谁提供 | Pin 如何匹配 | 2022 workflow 中的角色 |
|---|---|---|---|
| **库/image 排除** | 用户/实验配置列出同步库名 | `TRACE_Rtn -> RTN_Sec -> SEC_Img -> IMG_Name`，对库名做 substring match | NUS profiling command 明确排除 `libgomp.so.1`、`libiomp5.so`；整库统计被排除 |
| **函数/routine 排除** | 用户配置 `filter_exclude_rtn`；也支持 `filter_rtn` include | `TRACE_Rtn()` 取得 Routine，以 `RTN_Name()` 比对；exclude 使用名称 substring match | 工具能力；可比整库规则更细，但仍需要清单 |
| **显式 spin SSC 区间** | 用户或其他工具给 spin-start/spin-end SSC marker | marker callback 按 `THREADID` 更新 `spinActive[tid]`；有效 BBL counter 检查该状态 | 工具能力；不是自动发现任意自旋循环 |

此外 `filter_no_shared_libs` 可粗略只选主 executable 的 Trace；`looppoint:main_image_only` 则限制 loop marker 来源。二者影响面不同，不能把 marker 筛选与所有 BBV 过滤混为一谈。

### 6.2 Pin 在什么时候知道代码归属

Pin 提供 instrumentation callback。Pin 把一段 Trace 交给 tool 时，tool 可以查其 Routine、Section、Image。GlobalLoopPoint 的 `GlobalTrace()` 在这个阶段执行：

```text
Pin 提供 TRACE
    -> 查 routine/image
    -> 应用库/函数过滤规则
    -> 为允许统计的 BBL 插入 analysis callbacks
```

运行时并不是每执行一条指令就查询函数名/库名。归属判断主要用于生成插桩；动态执行时运行的是已插入的计数 callback。

### 6.3 raw 与 filtered 统计的插桩顺序

GlobalLoopPoint 的 global profiler 在 `GlobalTrace()` 中先调用 `InsertUnfilteredIcounting(trace, ...)`，再调用 filter `SelectTrace(trace)`。过滤拒绝时就返回，不再插入后面的有效工作/BBV callbacks。对于被选择的 Trace，BBL 计数路径：

```text
未过滤 BBL：raw += BBL_NumIns
              继续检查 spinActive[tid]
              若未处于显式 spin 区间：
                  更新 per-thread/global block counts
                  更新 slice timer
                  更新 BBV

过滤 BBL：  raw 仍可记录
              不插入后续 effective/BBV 计数
              原应用 BBL 仍照常执行
```

`CountBlock_IfGlobal()` 以 `BBL.StaticInstructionCount()` 批量更新计数，不是为每条应用指令执行函数名查询。该设计降低了统计调用粒度，但 Pin replay、每 BBL callback、global atomic/locks、BBV 更新仍有 profiling overhead，不是零开销。

### 6.4 过滤解决什么，不解决什么

过滤的是**region length 和 clustering feature 的统计口径**，不是应用执行：

- 等待/自旋指令可以进入 raw instruction count，便于核对过滤量；
- 它们不计入 LoopPoint 的有效工作和 filtered BBV；
- 生成 performance measurement 时，应用仍执行同步代码，实际 wait time/cycles 仍进入 S→E 结果。

这个过程有论文假设：实验根据已知 OpenMP synchronization library 排除代码；自动识别任意 busy-wait 是开放难题。整库排除可能误滤该库中的非同步工作；主程序 inline spin、静态链接同步逻辑或未知 runtime 可能漏滤。因此需要 per-workload rule manifest、raw/filtered delta 和审核结果。

## 7. DCFG loop-entry、slice timer 与 vector emission

NUS wrapper 对 N 个线程设定大致 slice size `N * 100,000,000` 指令。它用 global profile 和 global region mode，并允许 flow-control quantum（artifact 默认 1,000,000）。profile 的概念顺序是：

```text
累计有效统计达到 slice-size target
    -> slice/vector pending
    -> profile 继续执行
    -> 到下一个通过 DCFG/image 规则的 worker loop entry
    -> 在该 header 的 IPOINT_BEFORE 处理待输出 vector
    -> 记录当前结束 marker 的 PC/image/count/relative-count
    -> 重置 slice timer，开始下一个 region
```

因此 slice-size 控制大致长度；loop entry 负责把边界对齐到代码工作阶段。它不是“等整个 loop 的所有迭代执行完”，也不是 barrier，不能推导出所有线程都在同一 PC。

在 `enterLoop()` 中，如果 global profiler 的 vector pending，则调用 `EmitVectorForFriendGlobal()`，并传 `markerOffset=1`。注释说明 loop header 以 `IPOINT_BEFORE` 作为 marker，当前 header BBL 尚未执行；offset 用于正确表示后续 replay 的 marker occurrence。`EmitSliceEndGlobal()` 将 per-thread/global block counts 写出，并维护边界 PC/image/occurrence 信息。

达到 timer 但暂时没有合适 loop entry时，vector 可 pending 到后续 marker；如果应用退出，program-end 路径会处理未完成/partial slice。这个尾部 region 是一个特殊情况，不能把退出后的 idle loop 自动视为稳定计算 marker。

## 8. Flow-control：调度一致性而非同步过滤

`flowcontrol` tool 对每线程插入 instruction counting。达到该线程的 quantum target 后，线程进入工具内部 barrier/condition wait；所有当前活跃、未处于 syscall 的线程到齐后，FlowControl 提升下一段 per-thread target 并释放线程。它还注册 PinPlay sync、thread start/fini 和 syscall callbacks，以维护线程活动状态。

flow-control 的主要目的，是让 profiling replay 中线程进度可控/可复现，降低线程交错变化对 BBV 和 marker profiling 的干扰。它维护自己的 per-thread dynamic instruction counter/quantum；flow-control 插桩独立于 BBV 的 `SelectTrace()` 过滤。因此，被排除的同步代码仍会执行，也仍会推进 flow-control quantum；过滤改变的是有效工作/BBV，不是应用执行量或线程推进量。它与同步代码 filter 不同：

| 功能 | 处理对象 | 目标 |
|---|---|---|
| 同步过滤 | 进入有效 work/BBV 的代码统计 | 不让等待量定义“完成了多少计算” |
| flow-control | profiling replay 中各 thread 的运行进度 | 控制分析时的线程 interleaving/progress |
| unconstrained measurement | 实际性能模拟时 workload 的同步执行 | 让硬件模型中的锁竞争和 wait time 自然显现 |

Pinball/flow-control 下的 constrained profiling 为了可重复可能制造线程停顿；论文性能评估因此使用 unconstrained region simulation/binary-driven method，而非把分析期人为线程延迟直接当作性能结果。

## 9. per-thread BBV、拼接和聚类

GlobalLoopPoint 对 BBL 维护 block identity/count；profile 输出 per-thread BBV 和 global/diagnostic 数据。NUS wrapper 随后执行 `gen-concat-vectors <bbv basename> <thread count>`，生成 `.global.cv` concatenated vector，再把它作为 global BBV 输入 PinPoints/SimPoint clustering。

拼接意图是：

```text
vector(region) = BBV(thread0) || BBV(thread1) || ... || BBV(threadN-1)
```

如此保留哪个线程执行了哪些块，避免只对各线程 BBV 求和后丢失非均匀 parallel behavior。之后的 projection、K-means/BIC/representative 选择仍是 SimPoint/PinPoints clustering machinery。

Artifact wrapper 使用 `-dim 100` 等配置；这些是实验参数，不是 LoopPoint 必须永远固定的算法常数。region converter 结合 SimPoint representatives/weights、slice BBV 和 BB metadata 输出 start/end PC、image、absolute count、relative end count、weight/multiplier 与 warmup region CSV；Sniper controller 消费这些 marker。

## 10. W/S/E 与 Pin 时代 region controller 的关系

`pcregions.py` 对代表 slice 记录 simulation start/end marker，再按 `warmup_factor` 向前选择若干 profile slices，生成 warmup region marker。artifact 默认 warmup factor 为 2，是实验策略，不是论文证明对所有 workload 足够。

概念上：

```text
W: warmup checkpoint / warmup start
W -> S: 建立微架构状态，不计入 representative measurement
S: simulation representative region start marker
S -> E: measurement
E: PC-count region controller 停止这段仿真/统计
```

PC-count marker 精确定义“何时触发 controller”；它不单独保证 marker 对应同样工作，也不保证 warmup 充分。原 LoopPoint profile 倾向把 S/E 对齐到稳定 worker-loop marker；warmup 则可用更早的 region/slice 作为前缀。对任一新前端，marker schema 可不同，但 backend 必须有解释/触发该类型 marker 的 adapter。

## 11. 原实现已知限制

- 论文/实现的同步过滤不是通用 synchronization semantics analysis。主要实验假设同步代码在 runtime library 中，并按整个 library 排除；内联、静态链接、其他 runtime 需额外规则。
- 显式 spin SSC marker 是外部提供的起止点；不是自动识别。
- DCFG loop candidate 需是 worker loop；source/main-image 限制和循环统计帮助筛选，但仍需审查稳定性。
- flow-control 是 constrained profiling 机制；它不直接给最终 unconstrained performance。
- 对多个 thread count 需分别 profile；thread-id/per-thread BBV 的含义依赖运行配置。
- Warmup 长度需要足够，但论文将如何确定充分 warmup 留在范围外；artifact warmup factor 是具体配置。
- artifact 依赖 Pin/PinPlay/SDE/DCFG/Sniper 工具及特定 x86/Linux 环境。QEMU/香山移植不能因命令名相似就继承这些依赖的语义。

## 12. 与当前 QEMU/香山工程的差异

| LoopPoint 原流程 | 当前工程对应项 | 状态差异 |
|---|---|---|
| PinPoints whole-program multithread Pinball | QEMU 双 hart workload profiling | 不是等价 PinPlay replay；当前通过 discovery/final 双遍和 marker replay check 做有限验证 |
| Intel DCFG loop discovery | 动态 taken backward-edge candidate | 是动态近似，不是 DCFG natural-loop proof |
| Pin image/routine filter | app/exclude ranges、候选 spin body PC exclusion | 可审计规则已部分实现；不能自动识别所有同步语义 |
| BBL instrumentation/per-thread BBV | QEMU plugin pre-instruction callback 的每 hart BBV | 观察时点和执行/计数语义不同，不能直接认为数值逐项等价 |
| FlowControl quantum | 当前无 PinPlay 等价的 constrained thread progress controller | discovery/final marker sequence 一致不代表实现了 flow-control |
| per-thread vector concat | 当前中端有稳定 feature ID/SimPoint vector 写入 | 下一版公共接口计划把最终 vector 所有权移到前端 adapter；代码尚未迁移 |
| PinPoints/SimPoint clustering | 当前真实 SimPoint 3.2 集成 | 中端已在 lock fixture 验证，非前端算法正确性证明 |
| Pin/PinPlay marker simulation | QEMU global PC-count GCPT trigger | 双 hart lock fixture 功能通过；EMU W/S/E 尚未验证 |

## 13. 源码导航与研究来源

### 论文

Alen Sabu, Harish Patil, Wim Heirman, Trevor E. Carlson, “LoopPoint: Checkpoint-driven Sampled Simulation for Multi-threaded Applications,” HPCA 2022, pp. 604–618, DOI `10.1109/HPCA53966.2022.00027`。本机论文文件：`looppoint_hpca2022.pdf`。

### 论文时代源码位置

源码均以仓库名 + commit + relative path 锁定；文件 hash 见本地 `looppoint-reference-analysis-20261115/source-manifest.json` 和 `additional-source-manifest.json`。

- NUS artifact `nus-comparch/looppoint`, commit `d0e2e27da9979dea5890226e8bf2f44036ab8d26`：
  - `run-looppoint.py`: `make_mt_pinball`, `gen_dcfg`, `gen_bbv`, `gen_cluster`, `slice_size`, `flowcontrol`, Sniper commands。
  - `tools/pinplay/scripts/pcregions.py`: BBV slice -> representative PC-count region CSV、relative marker count、warmup region。
  - `tools/pinplay/include/global_isimpoint_inst.H`: NUS 时代 profiler/BVV bookkeeping。
- Intel `intel/pinplay-tools`, commit `2168daa362445ddb66599746a4f0e50c09f1c6f7`：
  - `GlobalLoopPoint/Drivers/FlowControlLoopPoint/global_looppoint.cpp`: tool initialization and component composition。
  - `.../global_looppoint.H`: DCFG load、loop identification、main-image marker instrumentation、`enterLoop()`。
  - `GlobalLoopPoint/Profiler/DCFG/filter.mod.H`: routine/image filtering。
  - `.../global_isimpoint_inst.H`: raw/effective BBL count、spin state、slice timer、BBV callback instrumentation。
  - `.../flowcontrol.h`: per-thread quantum and profiling barrier。

Intel repository paper-era files contain BSD-3-Clause license headers; NUS wrapper files contain MIT headers. Preserve upstream notices if copying code, and check bundled PinPlay/Pin/SDE licensing separately before redistribution.
