---
name: perf-explore
description: 在 perf-explore 中探索论文机制对香山的净性能收益，进行 GEM5 验证和按需 RTL 迁移，复用现有实验和证据门禁。
---

# perf-explore

与 [perf-analysis](../perf-analysis/) 配对：perf-analysis 负责性能分析，perf-explore 负责机制探索与实验入账。

阅读 [自主探索 Prompt](../../scripts/perf-explore/prompts/ai_entrypoint.md)，先用共享数据库检索历史，再做瓶颈定位、论文核心机制解构、可证伪实验、根因诊断与演进。每个阶段通过仓库顶层的 [scripts/pex](../../scripts/pex) 即时记录，默认共享目录 `/nfs/home/share/perf-explore`；在其他工作目录中使用该入口的绝对路径。

命令和数据字段见 [README](../../scripts/perf-explore/README.md)，案例原件归档见 [案例提炼](../../scripts/perf-explore/docs/cases.md)。构建、仿真和性能诊断使用目标仓库已有工具。保护现有修改、复用运行与原件、遵守预算；临时文件用 `~/.tmp`，验证 CLI 时同时隔离 `PERF_EXPLORE_HOME` 和 `PERF_EXPLORE_DB`，禁止在 node033/node035 仿真。每次交付只维护一份结论，不自动采纳优化。
