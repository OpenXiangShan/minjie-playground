# 多采样前端与公共中端接口设计

日期：2026-11-15。

状态：**最终 vector 交接仍是目标接口，尚未迁移；程序类型/方法兼容性 advisory 已实现。**当前 `looppoint_middle.py` 已验证的入口仍接收 per-hart region profile，并在中端生成 feature map/vector。本文定义下一版边界；不能把当前 LoopPoint 中端的通过结果视为公共接口已实现。

## 1. 三阶段的责任

前端负责定义采样语义并提供最终 region feature；中端负责聚类和 cluster 汇总；后端负责按具体 marker 保存/恢复及测量。前端可以采用不同区域选择方法，但应通过同一交接格式提供数据。

| 阶段 | 应负责的功能 | 不应由该阶段隐式决定的内容 |
|---|---|---|
| 前端与 frontend adapter | region 划分、代码过滤、BBV/其他特征采集、hart/thread 身份映射、feature ID 分配、拼接/求和/归一化策略、region marker 与可核算覆盖量 | 不隐式依赖中端再次拼接或过滤特征 |
| 公共中端 | 校验输入及行号映射、调用 clustering engine、保存 labels、选择代表点、核算明确权重口径下的 cluster 覆盖量、输出与输入 region 的关联 | 不假定 feature 是 `(hart, BB_END_PC)`，不固定为双 hart，不重做特征过滤或跨 hart 合并 |
| 后端及 method adapter | 将代表 region 的 marker 转成可执行 target；生成/恢复 checkpoint；执行 warmup/measurement；汇总测量结果 | 不假定所有方法都用同一种 PC/count 或 warmup 策略 |

这里“中端聚合”指**按 cluster 汇总 region 数和声明的覆盖量，并生成代表点结果**，不是再次把多个 hart 的 BBV 拼接或求和。性能测量后的外推汇总属于后端分析，需要明确测量指标及缩放假设。

## 2. 为什么把特征编码移到前端

feature ID 看似只是文件编码，但它背后的特征空间由采样方法决定：是否区分 hart/thread、是否合并同一 PC、是否过滤同步代码、是否使用其他特征，都影响聚类含义。公共中端只需要知道“第 i 行是 region i 的最终 vector”，无需知道某个维度来自哪个 hart 或 PC。

可以让各前端重复实现编码，也可以提供共享的 vector writer。推荐共享 writer 作为 **frontend adapter 的工具库**；前端决定特征语义并调用它，中端只消费结果。代码复用的位置不改变责任边界。

按用户规划，三种 frontend adapter 可分别提供：

| 前端 | 前端决定的 region 语义 | 交给中端的内容 |
|---|---|---|
| SimPoint adapter | 单程序单线程的 instruction interval 及相应特征 | 每 interval 一行最终 vector、边界和覆盖量 |
| LoopPoint adapter | loop/work marker 对应的 region、同步过滤及多线程特征组织 | 每 region 一行已编码 vector、边界和覆盖量 |
| BarrierPoint adapter | 所选 barrier/work 边界对应的 region 和特征 | 每 region 一行已编码 vector、边界和覆盖量 |

以上是本工程的适配边界设计，不表示三个方法的论文算法、权重、代表选择或恢复机制完全相同，也不表示后两种 adapter 已实现。

## 3. 前端输出包

前端发布一个不可变的 sampling input bundle；格式版本与当前 `looppoint-regions.jsonl` 接口分开标识。公共中端不得改写包内文件。

```text
frontend-output/
    sampling-input.json
    regions.jsonl
    features.bbv.gz
    feature-map.json       # 可选，但推荐用于解释和审计
    frontend-validation.json
```

### 3.1 Manifest

`sampling-input.json` 至少声明：

| 字段 | 语义 |
|---|---|
| `schema_version` | 目标接口版本；与旧 LoopPoint profile 区分 |
| `program_type` | 程序组织类型，区分单程序单线程、独立多程序和共享地址空间多线程 |
| `sampling_method` | 前端方法标识，如 `simpoint`、`looppoint`、`barrierpoint`；与实际执行的 clustering engine 分开 |
| `parallel_structure` | 声明串行、独立程序、规则循环、全局 barrier、动态任务等结构 |
| `properties` | 前端验证过的性质，例如 `global_barriers`、`stable_work_markers`；未知不能自动当成 true |
| `workload_identity` | binary/input/config 的身份和 hash |
| `execution` | workload 类型、hart/thread 数、绑定或迁移约定；单线程和多线程分别声明 |
| `regions` / `features` | region/vector 文件路径、SHA-256、行数 |
| `feature_policy` | 过滤、hart/thread 维度组织、拼接/求和及 normalization 的定义与版本 |
| `clustering` | engine、projection、K 搜索、seeds、代表选择和 weight 口径；由方法适配配置提供，不把 LoopPoint 参数硬编码为所有方法默认 |
| `coverage` | 允许汇总的 measure、unit、范围和缩放策略；若未声明可加 measure，中端只能报告 region 数，不生成 work multiplier |
| `completion` | 完整运行/显式 ROI 的范围、自然退出和前端验证证据；文件 hash 本身不能证明算法正确 |

`feature_policy` 在一次输入包内固定，同一 feature ID 在所有 region 中必须指向同一维度。不同前端/不同 workload 的 feature ID 可不同，中端不跨无关输入包混合聚类。

### 3.2 Region records

`regions.jsonl` 每行一个 region，至少包括：

```json
{
  "region_id": "region-0007",
  "vector_index": 7,
  "start": {"type": "method_defined", "payload": {}},
  "end": {"type": "method_defined", "payload": {}},
  "measure": {"name": "effective_instructions", "unit": "instructions", "value": 1000000}
}
```

示例中的 measure 只是一个可选口径；不能要求所有方法都用 effective instructions。`region_id` 唯一，`vector_index` 从 0 连续且与 vector 行号一一对应。前端可额外保存 per-thread work、raw 特征、排除量和其他诊断信息；公共中端不据此重新生成最终 vector。

Marker 的 `type/payload` 由前端声明、后端 adapter 解释。例如 instruction boundary、global PC occurrence 或 barrier event 不能无条件互换；即使 JSON 能读取，也不代表当前 QEMU backend 能按该 marker 恢复。Warmup 起点可由前端给出，或由明确的方法适配 policy 生成，不能统一强制“前一个 region”。

### 3.3 最终 vector

`features.bbv.gz` 使用现有 SimPoint sparse-vector 文件语法，每行对应一个 region：

```text
T:feature_id:count :feature_id:count ...
```

前端负责分配 feature ID，并完成所有跨 hart/thread 的拼接或求和。公共中端将 ID 视为不透明坐标，只校验维度编号、数值有效性、非空向量、行数和 region mapping；引擎支持的数据类型和 normalization 约定必须写入 `feature_policy/clustering`。本文件名不限制未来只能使用 basic-block 特征，但选择其他特征后必须记录其语义。

推荐的 `feature-map.json` 保存 ID 到来源的映射，结构可由前端扩展。中端只归档，不要求存在 hart 或 PC 字段。

### 3.4 程序类型与采样方法声明

前端输出必须保留程序类型和采样方法，公共中端据此做建议检查。现有旧入口为兼容历史 profile，允许通过可选 `--sampling-context` 提供同样的声明；未提供时不臆测程序类型。未来输入包缺失字段时给出 unknown warning 并继续，不因此终止 clustering。

```json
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
```

| `program_type` | 中文定义 | 可表达的运行情况 |
|---|---|---|
| `single_program_single_thread` | 单程序、单线程 | 一条主要软件执行流；可运行在具有多个 hart 的系统中，不能仅凭系统 hart 数认定它是多线程 |
| `multiprogram_single_thread` | 多程序、每程序单线程 | 多核分别执行独立程序；也包括分别执行同一个 binary 的独立副本，不能将副本当作共享地址空间的多线程 |
| `single_program_multithread` | 单程序、多线程 | 多个线程共同执行一个程序；线程与 hart 的对应关系需另行声明 |
| `mixed` | 混合结构 | 多个程序中又有多线程，需说明各自范围；当前检查只给建议 |
| `unknown` 或新值 | 未确认/扩展类型 | 警告后继续，不能视为格式不支持而直接停止 |

`parallel_structure` 建议值为 `serial`、`independent_programs`、`regular_loops`、`global_barriers`、`dynamic_tasks`、`mixed`、`unknown`。`sampling_method` 与程序类型分别声明，不做一一绑定。`feature_policy.thread_identity` 使用 `thread`、`hart`、`global` 或 `unknown` 表明特征组织，不能用“多个 hart”代替线程身份定义。

### 3.5 非阻断兼容性检查

规则是本工程的 advisory policy，依据输入声明提示需要复核的条件，不是证明某方法普遍可用或不可用的算法。用户可以采用非典型组合进行研究；中端不自动更换方法、参数、特征或过滤规则。

| 声明/组合 | 中端建议检查 | 行为 |
|---|---|---|
| 单程序单线程 + SimPoint | 没有命中的适用性提示 | 继续；没有警告不等于已证明精度 |
| 独立多程序 + SimPoint | 检查独立选点后联合阶段与共享资源干扰的代表性 | warning，继续 |
| 单程序多线程 + SimPoint | 检查 region/最终 vector 对同步与线程进度的覆盖 | warning，继续 |
| BarrierPoint + 全局 barrier 未确认 | 检查 `properties.global_barriers` 和实际边界证据；只声明结构名称不能代替确认 | warning，继续 |
| LoopPoint + work marker 未确认 | 检查 `properties.stable_work_markers` 与边界可重复性 | warning，继续 |
| 动态任务调度 + SimPoint/LoopPoint/BarrierPoint | 检查任务分布变化、marker 可重现性和代表性 | warning，继续 |
| 多线程特征按 hart 组织 + 固定绑定未确认 | 检查线程迁移与身份映射 | warning，继续 |
| 单线程声明 + `total_threads > 1` | 检查声明是否矛盾；hart 数量本身不触发此项 | warning，继续 |
| 类型或方法缺失/未知 | 保存原值并报告尚无对应规则 | warning，继续 |

报告保存为 `compatibility-report.json`：

```json
{
  "schema_version": 1,
  "rule_set": "sampling-advisory-v1",
  "check_scope": "declared_metadata_only",
  "decision": "continue",
  "warning_count": 1,
  "warnings": [{
    "severity": "warning",
    "code": "GLOBAL_BARRIERS_NOT_CONFIRMED",
    "message": "全局 barrier 条件尚未确认，请核对程序结构。",
    "fields": ["properties.global_barriers"]
  }]
}
```

warning 输出到 stderr，并归档到 manifest/JSON；**不把这些 warning 转成异常、非零退出码或用户确认流程**。文件不是 JSON object、vector 文件损坏/行数错配、工具执行失败等属于独立的数据或执行错误，仍可能无法继续；不能用“适用性只警告”掩盖这些故障。

兼容性 checker 已实现为 [`sampling_compatibility.py`](../../scripts/checkpoint/sampling_compatibility.py)，可单独消费上述 JSON，或将其作为未来完整 manifest 的一部分：

```bash
python3 scripts/checkpoint/sampling_compatibility.py \
  --input /path/to/sampling-context.json \
  --output /path/to/compatibility-report.json
```

现有 `looppoint_middle.py` 增加 `--sampling-context` 后也会调用该 checker，保留警告并继续原执行流程。但它当前仍是双 hart LoopPoint adapter：声明其他方法会额外提示 `IMPLEMENTATION_ADAPTER_MISMATCH`，不会自动获得单线程 profile、BarrierPoint marker 或最终 vector 输入能力；这些仍属于第 5 节的公共接口迁移工作。

## 4. 公共中端输出

| 输出 | 内容 |
|---|---|
| labels | 每个 `vector_index/region_id` 的 cluster assignment，覆盖全部输入 region |
| representatives | 每 cluster 的代表 region ID、vector index，以及采用的选择规则 |
| cluster summary | region 数、engine 原始 weight、可核算 measure 的合计及占比；原始 weight 和 measure weight 分别保存 |
| representative records | 引用/透传前端边界及方法 metadata；尚不强行转换为 LoopPoint JSON 或 QEMU target |
| middle manifest | 输入 hash、binary/version/hash、参数、命令、退出码、耗时和输出 hash |

若配置使用可加 measure 缩放，定义 `cluster_measure = sum(measure_i)`、`multiplier = cluster_measure / representative_measure`。只有同一 unit/范围且满足所选外推假设时才允许计算；没有有效 measure 或方法不采用这种外推时，输出不带该 multiplier。聚类通过不等于代表区测量成本具有同等代表性。

`looppoint.json` 与 `looppoint.targets.tsv` 放到 LoopPoint method/backend adapter 中，由公共代表点结果转换；不能让支持 BarrierPoint 的中端必须伪造 loop PC/count。

## 5. 当前代码与迁移顺序

| 项目 | 当前实现 | 目标实现 |
|---|---|---|
| 特征采集 | 前端输出 per-hart BBV/work | 保留，前端自行扩展不同方法 |
| feature ID/拼接/vector writer | 由 `looppoint_middle.py` 调用 | 移到前端 adapter，可复用 writer |
| 中端输入 | LoopPoint region JSONL，双 hart 验证 | 前端完成的 vector + 通用 region/manifest |
| 权重与 metadata | filtered work 及 LoopPoint marker | 可配置 measure；公共结果 + 方法专属 adapter |
| QEMU target | global PC/count 的 LoopPoint TSV | 保留该 adapter；其他 marker 需要对应 adapter 和单独验证 |

迁移按以下顺序进行，保留已验收的 LoopPoint 路径作为对照：

1. 将现有 feature writer 暴露为前端 adapter 工具，生成最终 vector 和 map。
2. 新增公共中端输入包验证和独立入口，直接运行已有 vector，不重新编码。
3. 将双 hart、LoopPoint marker、warmup 和 target TSV 的假设留在 LoopPoint adapter，公共层不再写死这些条件。
4. 为单线程、多 hart feature、不同 marker 和不同 measure 配置编写接口与负向测试；比较迁移前后 LoopPoint labels/代表点/targets，避免改变既有输入语义。
5. 先接入 SimPoint/LoopPoint adapter；BarrierPoint 等新 adapter 单独验收其 region、特征和 backend 触发语义，不以公共中端测试替代方法正确性验证。

验收要求：中端消费的 vector 与前端发布的文件逐字节一致；更换前端时不改公共 clustering 代码；同一输入与配置可重复；输出能回映所有 region；未知 marker 可在聚类中透传，但生成 checkpoint 前必须有对应 adapter，缺少时明确拒绝。
