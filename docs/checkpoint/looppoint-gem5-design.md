# QEMU LoopPoint 三阶段设计、数据接口与验证状态

更新日期：2026-11-15

接口演进说明：本文记录当前已实现并验证的 LoopPoint 路径。下一版拟将 feature ID 映射、跨 hart/thread 拼接及最终 vector 生成移到前端 adapter；公共中端只消费前端 vector 和 region 描述，负责 clustering 与 cluster 汇总。新边界、数据格式和迁移状态见 [多采样前端与公共中端接口设计](sampling-frontend-middle-contract.md)。最终 vector 公共接口目前尚未迁移到代码；程序类型/方法的非阻断兼容性检查已独立实现，并接入旧中端的可选 `--sampling-context`。两者状态不能混淆。

实际运行、分项测试及 QEMU 生成/恢复命令统一整理在 [运行与测试命令手册](looppoint-run-and-test.md)。

## 1. 总体定义：三个阶段

本流程把多线程性能切片拆成三个边界清楚、可单独检验的阶段。前一阶段的输出是后一阶段的显式输入；阶段之间通过文件格式传递信息，不依赖目录中残留的旧文件。

| 阶段 | 要回答的问题 | 主要职责 | 主要输出 | 当前状态概览 |
|---|---|---|---|---|
| **前端：区域发现与 Profile** | 程序中哪些循环/工作区间适合作为 region？哪些执行应作为同步等待而从有效工作特征中排除？ | 在双 hart 上运行 workload；发现动态 loop candidate；选择 marker；生成 region 边界、per-hart work 和 raw/filtered BBV | `looppoint-regions.jsonl`、loop discovery JSONL、选择清单 | 双遍动态 loop 流程已在双 hart lock fixture 验证；不是静态 DCFG loop discovery，也没有证明对一般程序的同步识别准确性 |
| **中端：特征聚类与代表点** | 如何把每个 region 的多线程行为编码、聚类，并选出代表 region？ | 拼接 per-hart BBV；调用 SimPoint projection、K-means/BIC；把 representative、cluster weight 映射为 LoopPoint metadata 和 checkpoint target | `simpoint_bbv.gz`、`simpoints0`、`weights0`、`looppoint.json`、`looppoint.targets.tsv` | 独立入口、BBV 不可变性、完整 labels、变长工作量 multiplier 已实现；人工 profile 与自然结束 lock fixture 的真实 SimPoint 验证通过；warmup 性能效果尚未验证 |
| **后端：多核 Checkpoint、恢复与测量** | 能否在代表 region 的触发点保存并恢复完整双 hart 执行状态，并据此评估加权性能？ | 按 global `(PC,count)` 触发；保存所有 hart 架构状态和共享 RAM；恢复后验证线程/锁/共享结果；最后执行 W/S/E 并和完整运行比较 | GCPT、marker sidecar、恢复验证记录、每 slice 测量及加权误差 | lock fixture 已完成真实代表点到全部 GCPT 的生成及恢复；复杂 workload、XiangShan EMU W/S/E 和性能误差尚未完成 |

总体数据流如下：

```text
双 hart workload
      |
      v
前端：动态 loop discovery -> loop/spin 选择 -> 最终 region profile
      |  looppoint-regions.jsonl + profile/selection records
      v
中端：per-hart BBV -> SimPoint clustering -> representatives/weights -> targets
      |  looppoint.json + looppoint.targets.tsv
      v
后端：QEMU/NEMU GCPT 生成 -> 多 hart 恢复验证 -> EMU W/S/E 与误差评估
```

术语约定：`hart` 指模拟器中的硬件线程上下文（QEMU vCPU）；只有固定线程绑定已验证时，才将 hart 视为稳定的程序线程身份。共享 RAM 是所有 hart 可访问的同一物理内存状态，不是每个 hart 各自一份；cache 状态是否保存由具体模拟器和 checkpoint backend 决定，本流程的 GCPT 不包含 XiangShan cache 内容。

数据目录约定：`<archive>/profiling-0/<workload>/` 保存 discovery/final profile 和前端产物；`<archive>/cluster-0-0/<workload>/` 保存 SimPoint 输出；`<archive>/checkpoint-0-0-0/<workload>/` 保存 metadata、targets 和 GCPT。每阶段必须验证其指定输入，不能因为文件存在就推定上游成功。

### 1.1 本轮分工与中端、后端状态

前端算法由用户移植。中端已按下表修复并验收，可直接消费兼容的前端 profile；测试范围与未完成事项分别列出。详细证据见第 7 节。

| 模块 | 已具备的功能 | 还缺什么 | 能否直接视为完成 |
|---|---|---|---|
| **中端：BBV 构造** | per-hart 联合 BBV、稳定 feature-ID map、确定性 gzip；聚类前后和 metadata 后 hash 一致 | 接入用户移植的前端 profile 后需做接口回归 | **已修复并验证** |
| **中端：聚类与代表点** | 独立调用真实 SimPoint，固定参数并保存完整 `labels0`；校验 representative/label/weight | 更复杂 workload 的代表性需另外评估 | **功能验收通过，范围见第 7 节** |
| **中端：metadata 与外推系数** | 区分 region-count weight 和 work weight；按 labels 汇总 cluster work 计算 multiplier；可配置 warmup region 数 | warmup 充分性和加权性能误差尚未测量 | **功能与算术验证通过，性能未验收** |
| **后端：QEMU 生成 GCPT** | global `(PC,count)`、双 hart 停止、状态保存和 sidecar 校验；fixture 的真实代表点全部生成 | 更复杂多线程 workload 需继续验收 | **fixture 端到端通过** |
| **后端：QEMU/LibCheckpoint 恢复** | 本轮 2 个真实代表 checkpoint 均恢复完成，双 hart/共享锁/结果检查通过 | Linux/futex/device、复杂 workload 与 EMU 尚未验证 | **限定 fixture 通过，通用恢复未验收** |

当前目标分为两个验收范围：先完成 **QEMU 环境中从前端产物到 GCPT 生成和功能恢复**；XiangShan EMU 多 hart restore、W/S/E 和性能误差属于后续范围。前一个范围通过，也不能将后一个范围标为完成。

## 2. 前端：区域发现与 Profile

### 2.1 目的与算法

前端负责确定 region 的边界和有效工作定义，不做聚类，也不生成 checkpoint。当前实现采用 two-pass 动态分析：

1. **Discovery pass：**QEMU 双 hart 运行 workload，记录实际 taken backward edge、对应 header、全局 PC occurrence、每次迭代的工作量和粗粒度指令类别，并记录动态观测到的 loop-body PC 集。
2. **Loop selection：**按重复出现及 compute evidence 选择候选 worker loop。迭代 work spread 作为诊断信息输出，不使用未经论证的统一阈值。
3. **Spin candidate 过滤：**保守识别“循环内有 load/atomic 活动，但未识别出 compute 或非 atomic side effect”的候选，将其动态观测到的 body PC 从第二遍的 effective work 和 filtered BBV 排除；raw work/BBV 仍保留以便审计。已知 runtime/synchronizer 地址还可通过用户提供的 `exclude-range` 排除。
4. **Final profile pass：**使用选出的 loop marker 和 exclusion PC 再运行同一 workload。global effective work 达到 interval 后，在下一个 selected loop header 结束 region；正常 region 边界对齐到选定的循环 header，程序退出时可产生最后一个 partial region。
5. **Replay consistency：**核对 discovery 与 final profile 中 selected marker 的每 hart `(PC,count)` sequence 是否一致；不一致时不能把 profile 交给中端。

该算法是动态 loop candidate selection，不是静态 DCFG natural-loop proof；spin 规则是保守启发式，不等同于 PinPlay 对同步库或 spin loop 的语义识别。QEMU plugin callback 观察执行前的 functional state，和 gem5 的 committed-instruction probe 计数时点不同，profile、target 与 sidecar 必须使用并记录一致的计数约定。

### 2.2 输入

| 输入 | 内容与约束 |
|---|---|
| Workload | 固定的 workload binary、输入数据及启动参数；Discovery、Final profile 和后端 replay 必须使用相同版本/输入 |
| Hart 配置 | 当前限定两个 RISC-V hart、QEMU system emulation 和 MTTCG；动态 work stealing、非确定性任务放置不在已验证范围内 |
| `app-range` | workload 指令地址范围，作为 application/user-work filter；plugin callback 不读取 privilege mode，混合 kernel/user workload 必须确保范围排除 kernel 执行 |
| `marker-range` | 允许进行 loop marker 分析的地址范围，必须正确覆盖目标程序代码 |
| `interval` | 控制 region 大致工作长度的 global effective instruction-work 阈值；实际边界会延后到 selected loop header |
| `exclude-range` | 可选的人工地址范围排除项，用于已知同步/runtime 代码 |

### 2.3 输出格式

所有 JSONL 文件均为 UTF-8，每行一个 JSON object。PC 使用带 `0x` 前缀的小写十六进制字符串，计数使用非负整数。

**A. Discovery loop event：**`discovery/looppoint-loops.jsonl` 每个实际 taken backedge 一行：

```json
{"hart":0,"header_pc":"0x81000096","header_count":2,"branch_pc":"0x8100009e","branch_count":1,"iteration":0,"iteration_work":0,"has_load":false,"has_compute":false,"has_side_effect":false,"has_atomic":false}
```

`header_pc/header_count` 表示 loop header 的全局 PC occurrence；`branch_pc/branch_count` 表示确认 taken 的 backward edge；`iteration_work` 和类别字段描述刚结束的迭代。首个 backedge 的 `iteration=0`、`work=0` 是 warm-up observation，不参与稳定性判断。

**B. Loop body PC map：**`discovery/looppoint-loop-bodies.jsonl` 每个 backedge 一行：

```json
{"branch_pc":"0x8100009e","pcs":["0x81000096","0x81000098","0x8100009e"]}
```

`pcs` 是动态观测的候选 loop body PC 集，不是静态 DCFG 自然循环节点集合。

**C. 选择器清单：**

- `stable-loop-markers.txt`：每行一个 backward branch PC；taken edge 确认后使用其 target 作为 loop header boundary。
- `spin-loop-work-pcs.txt`：每行一个从 effective work 和 filtered BBV 排除的 PC。
- 选择详情写入最终 `looppoint-profile-report.json` 的 `loop_selection` 对象，不单独生成 `loop-selection.json`。对象记录候选、规则、迭代样本数、平均工作量、work spread、compute fraction、spin 状态和 selected 状态。

**D. 最终 region profile：**`looppoint-regions.jsonl` 包含 profile header、连续编号的 region records 和 footer。Region record 示例：

```json
{"type":"region","index":0,"start":{"hart":0,"pc":"0x81000096","count":"1","kind":"taken","branch_pc":"0x8100009e","branch_count":"1"},"end":{"hart":0,"pc":"0x81000096","count":"202","kind":"taken","branch_pc":"0x8100009e","branch_count":"201"},"work":[1000,0],"raw_work":[1000,20],"excluded_work":[0,20],"fingerprint":"...","bbv":{"hart0:0x8100009e":100},"raw_bbv":{"hart0:0x8100009e":100,"hart1:0x810000b6":20},"global_bbv":{"0x8100009e":100},"raw_global_bbv":{"0x8100009e":100,"0x810000b6":20},"bb_inst":{"0x8100009e":9}}
```

`work`/`bbv` 是过滤后的 effective 数据；`raw_work`/`raw_bbv` 是过滤前数据；`excluded_work` 是两者差值。`hartN:BB_END_PC` 保留 hart 维度；`global_bbv` 供诊断，不作为当前中端的聚类向量。Footer 至少记录 `regions`、`work`、`raw_work`、`total_work`、`filtered_total_work`、`pre_region_work` 和 `post_region_work`。Region 求和必须与 footer 一致；coverage 按 covered raw region work / total raw work 计算。

### 2.4 当前完成情况

- 已完成双遍 profile orchestration：Discovery、loop 选择、过滤清单生成、Final profile、marker sequence replay 校验。
- 已在双 hart lock fixture 验证 loop header boundary、spin candidate body-PC 排除、raw/filtered work 与 BBV 同时保留，以及完整 profile footer。
- 当前仅支持两个 hart。自动 spin 分类范围有限；未实现静态 DCFG loop discovery、PinPlay constrained replay、equal-thread-progress 控制，也未验证动态 task scheduler/work stealing 场景。
- Profile 只有在 QEMU 自然退出、guest 输出 `HIT GOOD TRAP`、JSONL footer 完整且 totals 一致时才算完整。watchdog 截断或 guest 失败均不得进入 clustering。

### 2.5 检验方法与 LoopPoint 对齐

| 检验项 | 检验方法 | 对齐目标/边界 |
|---|---|---|
| Loop marker 语义 | 检查记录的是实际 taken backward edge，且 target/header 与动态执行一致 | 对齐 LoopPoint loop-aligned region 思路；当前不是 DCFG 静态自然循环证明 |
| Discovery 与 Final 一致性 | 比较 selected marker 的每 hart `(PC,count)` sequence | 使用相同 workload、输入、计数时点与 hart 配置 |
| Profile 完整性 | 检查自然 guest completion、footer、region 连续编号及 raw/filtered totals | 不接受超时截断的 profile |
| Filter 正确性 | 对 lock fixture 检查 owner loop 保留、spin body 被排除，同时 raw 记录完整 | 当前是可审计 heuristic，不宣称等价 PinPlay synchronization filtering |
| Coverage | 用 footer 的 raw totals 核算 region 覆盖比例及 pre/post-region 工作量 | 明确报告覆盖了多少程序执行，不能只报告 region 数量 |

### 2.6 官方 gem5 与论文对照

官方 gem5 `LooppointAnalysis` 从 SimpleCPU `Commit` probe 收集有效指令数、local per-core BBV、global BBV、basic-block length 和 backward-control marker；达到 `region_length` 后，在后续 backward marker 处触发 analysis exit。它提供分析统计基础，但不自行完成完整 DCFG loop discovery 或 PinPlay 级 region 选择。

HPCA 2022 LoopPoint 方法还包含 whole-program PinPlay constrained analysis、DCFG loop discovery、线程进度均衡、synchronization filtering 和 unconstrained region simulation。当前 QEMU 前端的动态候选发现与 spin heuristic 是逐步移植的近似实现，不能声称已与论文方法等价。

## 3. 中端：特征聚类与代表点

### 3.1 目的与算法

中端只消费完整的 Final profile，不执行 loop discovery，不重新过滤同步代码，不修改 hart 状态。独立入口为 [`looppoint_middle.py`](../../scripts/checkpoint/looppoint_middle.py)；原 pipeline 也调用这个入口。

1. 验证完整 footer、工作量、region 编号、双 hart BBV、marker 字段和类型，归档 profile 原件。
2. 对 filtered per-hart BBV 按 `(hart, BB_END_PC)` 分配稳定 feature ID，拼接为联合 sparse vector；使用固定 gzip header，确保相同输入得到字节相同的 BBV 文件。
3. 调用 SimPoint 3.2 projection、K-means/BIC。显式 `fixedLength=on`，因此 SimPoint 原始 weight 解释为 region 数占比；保存每个 region 的 cluster label 和 centroid distance。
4. 校验每个代表点属于所标 cluster、labels 覆盖全部 region、weight 与 labels 数量占比一致；按 labels 汇总 filtered work，再计算 work weight 和 multiplier。
5. 生成 warmup/simulation metadata、target TSV 和 manifest；不同代表点若共用同一 warmup target，通过 `checkpoint_region` 共享一份 GCPT。

### 3.2 输入

| 输入 | 来源与校验 |
|---|---|
| `--profile` | 前端完成的 `looppoint-regions.jsonl`；必须有 complete footer、从 0 连续的 region index、每 region 正有效 work 和非空 per-hart BBV。只消费前端 filtered `bbv/work` |
| `--simpoint-bin` | 显式提供的 SimPoint 3.2 executable；不依赖 `NEMU_HOME` 或 QEMU，manifest 保存 binary 路径/hash，日志保存工具报告 |
| `--output-dir` | 必须不存在或为空，禁止混用上次运行残留；失败保存 failed manifest，删除可误用的 target TSV |
| `--warmup-regions` | 非负整数，默认 1；0 表示从 S 保存，N 表示最多向前 N 个 region 的 start 作为 W；实际使用数量写入 metadata |
| 固定 clustering 参数 | `dim=100`、`maxK=50`、`numInitSeeds=5`、`iters=1000`、`seedkm=123456`、`seedproj=654321`、`fixedLength=on` |

生产者负责自然 guest completion、边界正确性和线程绑定证据。中端可校验 profile 文件本身的结构与守恒，但不能仅从 footer 证明真实 workload 成功；这些前端证据仍需保留。

### 3.3 输出格式

独立入口将全部产物写在 `--output-dir`，使用者可以直接将该目录内 metadata/TSV 交给后端。原 pipeline 使用 `cluster-0-0/<workload>/` 作为中端输出目录，并将 JSON/TSV 复制到 checkpoint 目录供既有流程使用。

| 文件 | 内容与格式 |
|---|---|
| `looppoint-regions.jsonl` | 前端 profile 的原样归档；不修改 BBV、work 或边界 |
| `feature-map.json` | `{ "hart0:0x...": 1, "hart1:0x...": 2 }`；feature ID 按 key 字典序分配，从 1 开始 |
| `simpoint_bbv.gz` | 每行一个 region，`T:feature_id:count :feature_id:count ...`；只编码 filtered BBV，metadata writer 不再写此文件 |
| `simpoints0` | 每行 `<representative_region_index> <cluster_id>` |
| `weights0` | 每行 `<simpoint_weight> <cluster_id>`；本配置为 region 数占比，保留原始输出 |
| `labels0` | 每行 `<cluster_id> <distance_to_centroid>`，行号依次对应 region index，从 0 开始 |
| `looppoint.json` | 每代表点的 simulation/warmup、cluster/work/multiplier、checkpoint alias 等信息 |
| `looppoint.targets.tsv` | 无 header，`region_id<TAB>trigger_pc<TAB>global_count<TAB>kind`；相同触发点只输出一次 |
| `looppoint-profile-report.json` | per-hart raw/filtered work、代表点汇总与权重口径 |
| `looppoint-middle-manifest.json` | status、输入/binary/实现/产物 hash、参数、命令、退出码、耗时、region/representative/target 数、warmup policy；不是性能精度证书 |
| `cluster.out.log` / `cluster.err.log` | 真实 SimPoint stdout/stderr，保留参数及 clustering/BIC 信息 |

LoopPoint JSON 每代表点新增或明确以下字段：

| 字段 | 语义 |
|---|---|
| `simpoint_weight` | `weights0` 原始数值，与 cluster member 数 / 总 region 数校验 |
| `cluster_work` / `cluster_region_count` | 由完整 labels 汇总的有效工作量和 region 数 |
| `cluster_weight` | 该 cluster 有效工作量 / 所有 region 有效工作量 |
| `weight_basis` | 固定为 `filtered_work`，显式区分 metadata 与 SimPoint 原始 weight |
| `multiplier` | `cluster_work / representative_work` |
| `warmup_region_count` | 本代表点实际向前选取的 region 数；第一个 region 为 0 |
| `checkpoint_region` | 需要装载的 GCPT 所属 region ID；多个代表点可共享该 ID，使用方不能再假设每代表点必有一份独立快照 |

Marker 对象保留 `source_hart`、`pc`、`count`、`kind`；taken marker 必须有 `branch_pc/branch_count`。TSV 的 taken target 使用 branch PC/count，普通 PC target 使用 PC/count；trigger 是 global occurrence，而非 source hart 局部计数。

### 3.4 当前完成情况

- 已实现独立中端 API/CLI；输入不依赖旧 selector、QEMU 或 NEMU，原 pipeline 已复用该实现并取消中端的额外 spin 过滤。
- 已修复 BBV 重写问题；manifest 检查并记录聚类前、聚类后、metadata 后 SHA-256。加入了输入被修改和 SimPoint 失败的负向测试。
- 已保存完整 labels；代表点归属、cluster 集合、weight 与 region 数占比均校验；变长 region multiplier 由 cluster filtered work 计算。
- 真实 SimPoint 在人工变长 profile 和自然结束 lock fixture 上通过；重复运行关键产物字节一致。fixture 的全部真实代表 checkpoint 也已生成并恢复。
- `warmup-regions` 参数与边界生成已验证；warmup 的 cache/predictor 效果、完整程序加权性能误差尚未评估。对一般程序的代表性不属于上述功能验证结论。

### 3.5 检验方法与 LoopPoint 对齐

| 检验项 | 检验方法与本轮结果 | 对齐目标/边界 |
|---|---|---|
| 输入一致性 | 真实 SimPoint 前后及 metadata 后 hash 相同；篡改输入负向测试拒绝 | metadata 不改变聚类输入，前端拥有过滤定义 |
| 特征语义 | per-hart sparse vector 与 feature map 核对；非法 hart/count、空 BBV、零 work 拒绝 | 保留 hart 维度；hart/thread 映射由前端保证 |
| 聚类完成性 | 实际 binary、参数、日志、退出码与产物 hash 均归档 | 使用 SimPoint clustering engine，不声称其实现 LoopPoint loop discovery |
| 代表点映射 | labels 完整、代表点属于 cluster、原始 weight 与 labels 数量占比相符；错配负向测试拒绝 | 只接受覆盖全部 regions 的 clustering 输出 |
| Multiplier | 人工变长 profile 和真实 labels 复算 cluster work、work weight 与 multiplier | 算术口径已验证；cluster 内单位工作成本相似是外推假设，仍需 full-run 性能对照 |
| Warmup/target | 0/1/N regions、首 region 无 warmup、共享 W 的 checkpoint alias 有回归测试 | 只验证 marker 生成和 GCPT 使用，不证明微架构状态预热充分 |

### 3.6 Multiplier 定义、使用与剩余验收

设 region 有效工作量为 `W_i`，cluster `c` 的代表点为 `r(c)`：

```text
cluster_work_c   = sum(W_i for every i with label[i] == c)
simpoint_weight  = number_of_regions_in_c / total_region_count
cluster_weight   = cluster_work_c / total_filtered_region_work
multiplier_c     = cluster_work_c / W_r(c)
```

因此变长 region 下不能直接用原始 `simpoint_weight * total_work / representative_work`。metadata 的 `cluster_weight` 现在明确是 work weight，原始数量 weight 单独保留。对于可按工作量缩放的代表区成本 `C_r`，可估算覆盖 region 的成本为 `sum(multiplier_c * C_r(c))`；该式依赖同 cluster 单位有效工作成本具有代表性，不适用于任意性能计数的无条件相加，也不自动覆盖 pre/post-region 工作。

剩余验收是用户新前端 profile 的接口回归、更复杂 workload 的代表性与动态行为评估，以及目标 EMU 上连续执行/恢复执行的 warmup 和 full-run 性能误差。中端基础功能不需要重写聚类算法。

## 4. 后端：多核 Checkpoint、恢复与测量

### 4.1 目的与算法

后端只消费中端生成且通过 schema 校验的 target/metadata，不重新选择区域或聚类。

1. 用 global `(PC, occurrence count)` 和 trigger kind replay workload；同一 PC 的 occurrence count 跨 hart 累加，和 gem5 共享 `PcCountTrackerManager` 的计数作用域一致。
2. `kind=pc` 在目标指令执行前触发；`kind=taken` 只有确认 backward branch 实际 taken 后才触发，并在约定的 header/destination 边界停止。
3. 目标命中时在指令边界协调停止两个 MTTCG vCPU host thread，保存所有 hart 的架构状态及一份共享 physical RAM，并写入 marker-count sidecar。若 target occurrence 已越过或 branch 未 taken，必须失败，禁止静默保存后续状态。
4. 使用匹配的 LibCheckpoint restorer 恢复，逐 hart 检查 PC/register canary、共享 RAM 和锁交接结果。
5. 后续在 XiangShan EMU 对每个代表点执行多 hart warmup `W→S`，再测量 `S→E`；按 multiplier 加权，并与 unsliced full run 的同口径指标比较。

GCPT 保存的是架构状态和 physical RAM，不是 gem5 checkpoint，也不包含 XiangShan L1/L2/L3 cache contents。恢复后的 cache state、warmup 行为和性能计数必须由目标 EMU 流程定义；QEMU/LibCheckpoint 功能恢复通过不代表 EMU 可直接恢复，也不代表性能外推准确。

### 4.2 输入

| 输入 | 内容与约束 |
|---|---|
| `looppoint.targets.tsv` | 中端输出；PC、global count、kind 必须与 profile marker 约定一致 |
| Workload 与 replay 配置 | 必须与 Profile 使用同一 binary、输入、hart 数和相关启动参数 |
| QEMU/NEMU checkpoint backend | 需要支持双 hart barrier、全部 hart 状态序列化和共享 physical RAM 序列化 |
| Restore backend | 必须匹配 GCPT/LibCheckpoint schema；若目标为 XiangShan EMU，还需独立实现/验证 hart、RAM 和启动状态装载 |
| Measurement 配置 | EMU build/config、warmup/measurement 定义、full-run baseline 和性能指标口径 |

### 4.3 输出格式

**A. GCPT 与 marker sidecar：**每个 target 生成一个 `.zstd` GCPT，包含一份共享 RAM 镜像和每 hart 架构状态；相邻 `.markers.json` 保存该快照对应的 global `pc_counts`。GCPT schema 属于当前 QEMU/NEMU backend，不能与 gem5 checkpoint 混用。

**B. 恢复验证记录：**每个 checkpoint 记录 target、实际 marker count、每 hart PC/register canary、共享 RAM 校验、guest completion/failure 和 negative-control 结果。

**C. 测量记录：**未来每个 representative 单独输出 JSON，记录 region/cluster/weight/multiplier、warmup 起止、measurement `S/E`、各 hart work、cycles/instructions/performance counters 和退出状态。汇总记录包含 unsliced baseline、weighted estimate 与 relative error。该格式是目标契约，EMU 实测尚未完成。

### 4.4 当前完成情况

- 人工 target 的双 hart GCPT 生成和 LibCheckpoint 恢复 fixture 已验证：锁持有者继续释放锁、等待 hart 继续执行、寄存器 canary 和最终共享结果正确；损坏寄存器及 not-taken target negative control 能被拒绝。
- 本轮 owner-loop 范围受控的自然结束 lock fixture 已完成 profile → 真实 SimPoint → 2 个代表 target → 全部 GCPT → 恢复完成。该证据限定于小型 fixture，不覆盖一般 workload。
- Linux/futex/device 状态的全面覆盖未验证；XiangShan EMU 的多 hart restore、W/S/E 运行和 cache warmup 未验证/未完成。
- 因此当前后端证据支持的是指定 fixture 上的 GCPT/LibCheckpoint 功能恢复，不支持宣称通用 OS 状态完整或多线程性能外推已准确。

### 4.5 检验方法与 LoopPoint 对齐

| 检验项 | 检验方法 | 对齐目标/边界 |
|---|---|---|
| Trigger 精确性 | 核对 global `(PC,count)`、trigger kind、branch taken 状态和 sidecar | 与 profile marker 和 gem5 global PC-count 语义一致；禁止晚触发快照 |
| 多 hart 状态 | 每 hart PC/register canary，验证所有 hart 均从对应状态继续 | 不是只保存/恢复 hart 0 |
| 共享 RAM/锁恢复 | 在 owner 持锁、waiter 等待等指定点保存并恢复；验证 unlock、waiter progress 和共享结果 | RAM 是共享的一份物理内存映像；锁变量随 RAM 一起恢复，不单独序列化为“锁对象” |
| EMU 接口 | 单独验证 GCPT 到 EMU 的 RAM/hart 状态装载，再运行小型双线程程序 | LibCheckpoint smoke test 不等价于 XiangShan EMU restore |
| 性能外推 | 完整 unsliced run 与所有代表区 W/S/E 指标按 multiplier 加权比较，报告相对误差 | 只有此项完成后，才能判断采样精度和减少 detailed simulation 的实际收益 |

### 4.6 QEMU 后端待完成工作与验收产物

| 模块 | 后续必须完成的工作 | 检验方法 | 必须归档的验收产物 |
|---|---|---|---|
| QEMU 生成 GCPT | 用完整 profile 的真实代表点生成全部 checkpoint；逐项关联 representative、W/S/E、target 和 archive；检查 target 去重或同一触发点复用是否需要支持 | 逐 target 验证 marker count、kind、所有 hart 状态和共享 RAM；检查预期集合与实际集合一致，任何漏点、越点或不支持的重复 target 都应明确失败 | 输入 metadata/TSV、QEMU 版本/hash、命令、日志、全部 GCPT/sidecar、逐点生成结果 |
| QEMU/LibCheckpoint 恢复 | 为全部代表 checkpoint 建立可重复的恢复验收；从现有 lock fixture 扩展到适用范围内的复杂共享内存 workload | 每个 checkpoint 恢复至正常结束，或预先定义的可校验终点；检查所有 hart 前进、锁交接、共享输出及负向损坏控制；与同输入连续执行的可确定结果比较 | restorer 版本/hash、恢复命令、逐点日志、guest 结果、连续执行参考结果、逐点 PASS/FAIL 与原因 |
| OS/device 范围确认 | 对实际目标 workload 列出运行时依赖，确认是否包含 Linux、futex、interrupt/timer 或 device 状态 | 若依赖这些状态，必须分别检查保存/恢复覆盖与行为；若未验证，只能将验收范围限定在已经验证的执行环境 | workload/environment 清单、状态支持矩阵及测试证据 |

现有 `result.json` 的证据是 `functional_restore=pass`、`negative_control=pass`、`non_taken_marker_rejected=true`；同时 `emu_modified=false`、`sampling_accuracy=not_tested`、`performance=not_measured`。这些字段连同逐 snapshot 的 hart/lock/shared-result 记录支持已有 fixture 的结论，不构成通用 workload 或性能验收。证据文件为 `looppoint-experiments/20261115-looppoint-final-gate/result.json`。

## 5. 阶段间数据与验收门

| 交接点 | 必须传递的数据 | 下游启动前的 gate |
|---|---|---|
| 前端 → 中端 | 完整 `looppoint-regions.jsonl`、discovery/selection records、profile report | 自然结束；footer totals 守恒；region 连续；marker replay 一致；coverage 和过滤量可核算 |
| 中端 → 后端 | `looppoint.json`、`looppoint.targets.tsv`、SimPoint outputs 和运行 manifest | vector hash 未变化；SimPoint 真正运行；representative 可映射；weight 和为 1；multiplier 口径通过验证 |
| 后端 → 性能结论 | 每个 representative 的 GCPT、sidecar、restore records、W/S/E measurement 和 baseline | 每个 target 精确命中；所有 hart/RAM 恢复正确；完整运行与切片均成功；输出加权相对误差 |

**不得跨越的结论边界：**能生成 checkpoint 不代表 region 选择正确；恢复锁 fixture 成功不代表所有多线程程序都能恢复；SimPoint 有 representative/weight 文件不代表输入采用了正确的 LoopPoint region；只有完整 workload 对照才能讨论采样性能误差。

### 5.1 用户移植前端时的交接要求

前端算法内部可以替换；使用 `looppoint_middle.py --profile ...` 可直接导入完成的 region profile，无须运行旧 selector。`step_looppoint.py` 的前端结束后也调用同一中端入口；中端不再进行额外同步过滤。

| 前端应提供的数据 | 中端/后端的使用方式 | 对接时必须明确的约定 |
|---|---|---|
| `looppoint-regions.jsonl` | 中端按 region 编号构造 vector，并把聚类结果映射回边界 | header/region/footer 结构保持兼容；index 从 0 连续；raw/filtered work 与 BBV 口径一致 |
| Region start/end marker | 中端生成 simulation/warmup；后端匹配 target | 全局 `(PC,count)`、`kind`、taken branch provenance、执行前/提交后的计数时点；不能静默将 per-thread count 当作 global count |
| Per-hart BBV 与 work | 拼接特征并核算有效工作量 | 当前实现限定双 hart；OS 线程迁移时 hart 不能直接替代 thread ID，需另行映射或约束 |
| 过滤记录 | 说明哪些 PC/range 被排除及原因，支持 raw/filtered 审计 | 由前端确定过滤规则；中端不得悄悄再应用旧 spin selector 改变统计口径 |
| 完成与覆盖记录 | 决定是否允许进入 clustering | 自然结束、footer totals、pre/post-region work 和 coverage；新前端提供自己的边界/选择校验证据，不能仅依赖旧 two-pass selector 的记录 |
| Binary/input/config 身份 | 后端 replay 同一 workload | 中端 manifest 已记录 profile/binary/代码及产物 hash；这里 binary 指 SimPoint。Workload binary/input hash、hart 绑定、地址范围与 marker 计数约定仍由前端另行提供 |

**对接验收顺序：**先用已知结果的小 profile 验证 BBV、weight/multiplier 和 marker mapping，再用完整多线程 workload 运行真实 clustering、生成全部 GCPT 并逐点恢复。前端移植完成与中端/后端验收应分别记录，不能因为数据格式能读入就认定全流程可用。

## 6. gem5 与论文实现边界

源码对照基于本地 `gem5-official-looppoint` commit `9d368896ce119c17e1289dcbb18f33624724b843`。

官方 gem5 有两类相关机制：

1. `src/cpu/simple/probes/looppoint_analysis.cc` 从 SimpleCPU `Commit` probe 收集分析数据，包括有效指令统计、local per-core BBV、global BBV、basic-block length 和 backward-control marker；达到 `region_length` 后在后续 marker 处触发 analysis exit。Python 可在 analysis interval 间读取/清除统计数据。
2. `src/cpu/probes/PcCountTracker*` 给各 core 的 `RetiredInstsPC` probe 挂 tracker；所有 tracker 共享一个 manager，因此 PC occurrence count 是跨 core 全局计数。`gem5/resources/looppoint.py` 消费预先生成的 region start/end PC-count、warmup 和 multiplier，并由 checkpoint exit handler 调用 gem5 原生 `m5.checkpoint()`。

gem5 负责分析统计基础和 PC-count checkpoint trigger/backend，但不自行完成完整 DCFG discovery、LoopPoint 论文的 PinPlay constrained analysis，也不自动执行 SimPoint clustering。HPCA 2022 论文还包含线程进度均衡、同步过滤和 unconstrained region simulation。当前 QEMU 路线分别实现了动态 region 前端、SimPoint 中端接入和 GCPT 后端；每一项的符合程度以本文各阶段的完成状态与验证证据为准，不能仅凭接口相似宣称与论文等价。

## 7. 验证记录

### 2026-11-14 基线验证

- QEMU build 通过：`ninja -C /nfs/home/zhengzhongqiang/WorkL3Prefetch/qemu-build-looppoint -j8 qemu-system-riscv64 contrib/plugins/liblooppoint.so`。
- QEMU core 单元测试 `tests/looppoint/test-core.c`：10/10 通过，覆盖 global marker count、每 region 重置 global BBV、taken/not-taken backward-branch 分类。
- Python pipeline tests：22/22 通过。
- 双 hart GCPT lock restore smoke test 通过两个 target 的生成和恢复、lock release、waiter progress、hart register canary、最终共享结果、寄存器损坏 negative control，以及 not-taken target 拒绝。证据：`looppoint-experiments/20261114-qemu-loop-marker-final-verify/result.json`。
- Fixture 自然结束并输出 `HIT GOOD TRAP`，生成 1001 个 region，footer 验证通过；一次运行记录 1,005,676 条有效指令，SimPoint BBV 为 203 bytes。host-thread interleaving 会影响精确工作量；此结果只验证 fixture profile integrity，spin loop 排除后大部分 region 仅 hart 0 有有效工作。
- 未找到 SimPoint binary，未执行 clustering；XiangShan EMU restore、W/S/E、完整 workload weighted performance error 和完整 HPCA 2022 DCFG/PinPlay methodology 未验证/未实现。

### 2026-11-15 动态 Loop 前端验证

- 加入 dynamic loop event、selected-marker 输入、loop-body PC 统计、raw/filtered BBV 和 work-PC exclusion 后，QEMU rebuild 通过；QEMU core tests 13/13、Minjie Python tests 25/25 通过。
- 双遍 QEMU lock fixture 选择 owner branch `0x8100009e`、header `0x81000096`；识别 waiter atomic-spin branch `0x810000b6` 和 body PCs `0x810000ae`、`0x810000b0`、`0x810000b2`、`0x810000b6` 为过滤对象。
- Final profile 输出 1000 个 region；effective work 为 1,003,759，raw region work 为 1,455,388，pre-region work 为 794，排除 effective work 的指令为 451,629。Discovery 与 Final profile 的 selected marker per-hart `(PC,count)` sequence 完全一致，raw/filtered BBV 均保留。此证据证明 fixture 流程，不证明对一般程序的 spin-loop 分类准确。
- 双 hart GCPT restore smoke test 在前端改动后仍通过。证据：`looppoint-experiments/20261115-looppoint-final-gate/result.json`。
- 新 profile 尚未运行 SimPoint；DCFG natural-loop proof、PinPlay-equivalent deterministic replay/equal-progress control、dynamic task scheduler、EMU W/S/E 和 weighted performance error 仍未验证。

### 旧 `lu_ncb` 截断试验的证据边界

2026-11-14 的 profile 被外部 watchdog 截断，只完成 220 个 region；后续对已完成 BBV 得到 6 个 representatives 和 6 个 GCPT，但一个 representative 恢复后未跑完 benchmark。该试验不是完整 workload profile，也不能用来证明覆盖率、采样精度或完整运行加速。

### 2026-11-15 中端修复与真实 SimPoint 验收

- 真实 SimPoint：`simpoint-looppoint-validation/bin/simpoint`。此前“没有可用 binary”的表述应更正为“之前运行未找到/未使用本地 binary”；本轮已实际执行。
- 独立中端回归覆盖 BBV 不可变性、失败/篡改输入拒绝、labels/weights/representative 错配、变长 work multiplier、warmup 0/N、checkpoint alias；可用 `LOOPPOINT_SIMPOINT_BIN` 启用真实 SimPoint 集成测试，本轮 36/36 通过（包括真实 SimPoint 集成），日志为 `unit-tests-final.log`。
- 人工 3-region profile 的有效工作量为 10、90、20。真实 SimPoint 将第 0/2 region 分一类：region-count weight 约 2/3，work weight 为 30/120=1/4；以 region 0 代表时 multiplier 为 30/10=3。另一类为 region 1，multiplier 为 1。两次运行结果相同。
- 首次宽 marker 范围的双遍 fixture 自然结束，但 discovery/final selected marker 集合不同，校验拒绝；原始日志保留，未当作中端或前端通过证据。
- 随后采用 owner-loop marker 范围 `0x81000086:0x810000a2`、显式 waiter 同步排除范围 `0x810000a2:0x810000ba` 的 fixture。Discovery 约 1.12 秒、Final profile 约 1.32 秒，均自然结束；Final profile 为 1000 regions，selected marker replay 一致。
- 实际 SimPoint 选出 2 个 representatives，重复运行 BBV/feature map/simpoints/weights/labels/metadata/targets hash 一致。两个 target branch occurrence 为 1 和 199601，全部 GCPT 生成约 0.32 秒；恢复约 0.12/0.07 秒，两个 hart 的寄存器/权限/PC、持锁/等待和共享结果由 41 到 42 全部通过。耗时仅是小型 fixture 的 functional simulation，不是 detailed simulation speedup。
- 证据目录：`looppoint-experiments/20261115-middle-validation/`。`run-validation.py` 记录 profile/重复中端验证，`run-backend-validation.py` 记录真实 targets 的 GCPT 生成和恢复；`owner-scoped/result.json`、`owner-scoped/backend-result.json` 和中端 manifest 保存结果。中端最终代码的重复回归与产物保存在同目录 `owner-scoped/verified-middle*`，对应恢复结果为 `owner-scoped/verified-backend-result.json`。独立审计脚本 `audit-middle.py` 复算 labels、weights、multiplier 并核对 manifest 与最终代码 hash，汇总为 `verification-summary.json`。
- 未改动 EMU；未测量 warmup 充分性、完整程序采样性能误差或复杂 workload 代表性。

### 程序类型与采样方法的 advisory 增量

增加 `sampling_compatibility.py`，按 `program_type`、`sampling_method`、并行结构、marker/barrier 声明和线程身份提供非阻断 warning。现有中端通过 `--sampling-context` 可调用检查并将报告归档，warning 不改变其 complete/failed 的实际执行结果。旧版 36 项测试对应前一轮；本增量测试结果见对应运行记录，不覆盖公共 vector 接口尚未完成的迁移。

### QEMU 中端/后端全新目录复验

新增 [`verify_looppoint_lock_qemu.py`](../../scripts/checkpoint/verify_looppoint_lock_qemu.py)，结果见 `looppoint-experiments/20261115-qemu-middle-backend-fresh/result.json`。复用完整 1000-region profile，当前中端真实选出 2 个 representatives；全部 2 个 GCPT 重新生成并在 QEMU 恢复到正常 guest completion。两个 hart 的状态、持锁等待现场和 guest 最终共享结果通过，损坏 hart 1 的 s2 后 guest 正确产生 BAD TRAP 99。50/50 代码测试通过。

旧 ad-hoc runner 的恢复日志路径存在读取旧轮次输出的风险，本轮修正后保留旧证据不改写；本次结论只采用全新目录的命令与对应输出，不能用旧 runner 的 pass 字段代替验证。过程、复跑命令和范围见 [QEMU checkpoint 验证](qemu-checkpoint-verification.md)。该验证不重新评价前端算法或 EMU/性能精度。
