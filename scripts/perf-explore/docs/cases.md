# 历史案例提炼与证据边界

本次只读提炼历史实验，没有重跑微架构仿真。论文原文和文本已在 `/nfs/home/share/perf-explore/papers/` 按 SHA256 校验；下表报告与证据快照保存在 `/nfs/home/share/perf-explore/references/`，归档保留原始内容，其中历史路径只作来源记录。实验结构化摘要可通过 `pex query` 检索，原始仿真日志和实现仍按账本中的 `artifact_path` / `log_path` 下钻。下面数字属于相应历史范围，不能用来宣称本次重新验收或直接启用 RTL。

| 案例与已读原件 | 真实思考路径 | 转成通用方法 |
|---|---|---|
| `/nfs/home/share/perf-explore/references/prefetch_discovery_playbook.md` | 17 引擎论文移植仅约 +0.290%；TEA 访存并集与热点轨迹发现规则流过远、大跨步训练被过滤、指针邻行污染、L2 冗余。保留原生栈，改距离/训练/单口查重/CDP 单行；报告 s25 的 145 点收益 +2.557%。 | 先找真实残余；解构核心诊断思想；复用已有能力；少发请求可以让有用请求更及时。检查各层提示与资源交互，不能只追预取准确率。 |
| `/nfs/home/share/perf-explore/papers/00d1fe02d61307ceab5fb077c773cc60ae6123114f3e64ba38bf4976cd0c6679.txt` 与 `/nfs/home/share/perf-explore/papers/e5eeec94ea4d29388200d8f00e21c47f401e9349c6ea66472ec5564e895a5de8.pdf` | BertiGo 原文指出冗余请求浪费预取队列/端口，IP 单独索引丢失路径上下文；提出 region 位图过滤和 IP-path 签名。此处是原文调研，无本轮香山性能实测。 | 将去重与上下文抽成独立可验证机制，先核对香山已有能力、地址域、在途反馈及误过滤风险；不能把论文成绩当作移植成绩。 |
| `/nfs/home/share/perf-explore/references/prefetch_agent_v2_report.md` | 先逐 PC 残余→trace 切片→因果最小案例→模式族，再生成有限状态子机制、离线回放、接入在线 gate。12 点 engine0 在 Lite 上 +2.262%，Page Successor 在 s25 上有 −22.61% 单点；组合全开更差。该文的 145 点/holdout 当时尚不闭合。 | 两阶段探索：诊断与机制生成分开；离线回放只负责筛选；逐引擎、四角与 LOO 找负干扰；冻结 holdout；保留历史进度时间戳。 |
| `/nfs/home/share/perf-explore/references/prefetch-dram100ns-20261221/report.md` | 后续报告使用更晚的 8 方案完整签核集，同时明确本机源码快照没有可核对的历史 Git 对象；不能把早期报告的 worktree/commit 当作当前已复现身份。 | 同一研究的不同日期/基线/身份分别入账；优先更完整证据，保留早期局限，不覆盖历史。 |
| `/nfs/home/share/perf-explore/references/clean_first_plru.md` 与 `/nfs/home/share/perf-explore/references/clean_first_plru.evidence.json` | 先按 inclusive L2 的真实 release 契约淘汰无触发插入。TrueLRU 额外 420 KiB，milc ROI −0.064%，warmup 混入却会误显优势。改复用 0-bit PLRU；miss/writeback 改善仍有回退。离线共享祖先反例分离年龄表示；固定 stash 后测试 WBFull 年龄 touch。五点最佳组合 +5.763%，milc +3.734%，仍有 dirty-reuse 反例。 | 先查契约/ROI与成本；重写结构；区分 victim、年龄更新、SRAM仲裁和吞吐；正交消融验证根因。五点几何均值不能冒充完整套件或正式 CI。 |
| `/nfs/home/share/perf-explore/references/clean-first-followup-20261211/analysis.json`、`/nfs/home/share/perf-explore/references/clean-first-followup-20261211/runtime-identity.json` 与 `/nfs/home/share/perf-explore/references/clean-first-followup-20261211/findings.md` | 归档分析记载 145 点 +1.109513%，但所有点 seed 不同；不能当作同 seed 因果消融或 0-cycle 对齐证据。 | 成绩、实现正确性、受控归因、官方对齐和采纳分别判断。 |
| `/nfs/home/share/perf-explore/references/uarch_squeeze_l1d_d2_report.md` | 预取收敛后重新做 native/s25 双背景残余画像，BankConflictReplay 仍为 32.25/KI；用冲突来源探针与地址分区验证。D2 在 s25 上 +1.0637%；D4 单开更强，组合却有 milc −11.295% 尾部。 | 非预取方向同样适用：重新定位残余；互斥探针；双背景四角；用组合边际、成本和尾部选择，而非独立最佳均值。 |
| `/nfs/home/share/perf-explore/references/mdp.md`、`/nfs/home/share/perf-explore/references/mdp.evidence.json`，以及 `/nfs/home/share/perf-explore/references/pg-mdp-v2-perf-2026/analysis_and_exploration_zh.md`、`/nfs/home/share/perf-explore/references/ssbench-mdp-v2-perf-2026/findings.md`、`/nfs/home/share/perf-explore/references/mdp-oracle-upperbound-2026/oracle_upperbound_report_zh.md`、`/nfs/home/share/perf-explore/references/mdp-smb-breakthrough-2026/report_zh.md` | 旁路与重放计数改善不等于收益；学习但未注值可完全不生效。条件 Oracle 支持从通用等待转向更早合法传值；早 PRF/SQ 与应用时机联合改动带来收益，准确率继续升高却因覆盖下降而变慢。 | 先看实际应用；区分准确度/覆盖/时机/恢复；用条件上界决定方向；联合改动不伪装成单因素证明。 |

这些案例支持一条通用链条：历史检索与冻结基线 → 残余瓶颈与条件上界 → 核心机制/MVP → 正确性与生效度 → 正负贡献分解 → 按根因选择机制演进 → 受控消融与全范围验证 → 结论及负结果入账。可执行版本只有一份：[自主探索 Prompt](../prompts/ai_entrypoint.md)。

Clean-First 证据对应 L3。迁到 L1D 替换时必须重查该层插入、命中、回填、脏回写、原生年龄状态和时序契约；这里的 L1D D2/D4 是 bank 分区案例，不是替换算法实测，不能混用其成绩。
