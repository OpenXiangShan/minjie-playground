# perf-explore

通用微架构自主探索 Prompt 和共享论文/实验账本，与 [perf-analysis](../../skills/perf-analysis/) 配对。Python 3.11+，只依赖标准库。AI 负责研究判断；构建、仿真和性能诊断复用目标工程已有工具。

唯一 CLI 入口是 [scripts/pex](../pex)，可用绝对路径从任意工作目录执行。下列相对命令在仓库根目录运行；`pex` 表示指向该入口的别名或函数。全局 `--home` / `--db` 参数放在子命令之前。

## 日常使用

```bash
scripts/pex init
scripts/pex query "cache bottleneck"
scripts/pex paper --title "论文标题" --path /绝对路径/paper.pdf \
  --subsystem cache --insight "核心机制、基线差异、最小落点与冲突" --survey-status reviewed
scripts/pex start --id cache-study --title "缓存瓶颈探索" \
  --goal "先诊断残余，再验证最小机制；填写实际预算" --worktree /绝对路径/worktree
scripts/pex iterate --id cache-v1 --run cache-study --variant D2 \
  --hypothesis "分区可减少 bank 冲突" --expect "replay/KI 和代表点 CPI 同时下降"
scripts/pex update iteration cache-v1 --data @/绝对路径/result.json
scripts/pex update run cache-study --data '{"status":"completed","lessons":"适用条件、失败坑点及下一步"}'
scripts/pex list papers --limit 100 --offset 0
scripts/pex list iterations --run cache-study
scripts/pex show runs cache-study
scripts/pex stats
```

命令为 `init`、`stats`、`paper`、`start`、`iterate`、`update`、`list`、`query`、`show`；详情见 `scripts/pex <命令> --help`。`init` 初始化或检查 schema；查询命令以 SQLite 只读模式打开已有账本。

`paper --path` 将本地论文复制到共享 `papers/<sha256>.<ext>`，校验内容并按哈希去重，同时记录来源路径。只有元数据时可省略 `--path`。将返回的 paper id 通过 `start --paper-id` 或 `update run --data` 关联到探索。

`start` 立即入账，在 `runs/<id>/ai_task.md` 生成包含完整 [自主探索 Prompt](prompts/ai_entrypoint.md) 的任务书，绑定实际 home/DB、run id、目标、瓶颈和工作区。已有任务书不覆盖。新变体使用新 id 和 `iterate --parent <父轮id>`，run 也支持 `--parent`。相同内容更新不会重复生成事件。

`--data` 接受 JSON 对象或 `@绝对路径`。核心字段包括 `bottleneck`、`hypothesis`、`root_cause`、`lessons`、`metrics`、`evidence`、`worktree`、`artifact_path`、`log_path`；各表字段以 `show` 结果为准。`metrics`、`evidence` 等 JSON 字段整体替换，更新前先读取并合并。路径存绝对路径，时间为 UTC；收益用小数，记录 scope、baseline/candidate、seed/ROI/点集/权重，未测值用 null。

状态为 running/completed/promising/rejected/blocked；completed 表示实验结束，正式采纳需另有验收证据。外键与谱系校验阻止悬空引用、跨 run 父轮和循环。`list` 默认每页 100 条，`query` 默认每表 50 条，limit 为 1–1000，offset 用于分页。`query` 搜索论文、探索和迭代中的文本字段，包括 JSON 摘要、指标和原始路径。

## 文件与共享存储

```text
scripts/pex                              唯一 CLI 入口
scripts/perf-explore/cli.py               命令与论文复制
scripts/perf-explore/store.py             SQLite 账本与目录锁
scripts/perf-explore/prompts/ai_entrypoint.md
scripts/perf-explore/docs/cases.md
skills/perf-explore/SKILL.md               Agent 技能入口
```

用法见本 README，方法论与证据边界见 [案例](docs/cases.md)。默认共享目录为 `/nfs/home/share/perf-explore/`：

```text
exploration.sqlite3        papers、runs、iterations、events、imports（schema v2）
papers/<sha256>.<ext>      论文原文及文本
references/               案例参考报告与证据快照
runs/<id>/ai_task.md       探索任务书
```

`imports` 保留已有来源回执以兼容共享 schema；日常命令只写核心记录和事件。原始仿真产物通过账本引用，案例参考文档归档到共享目录。

路径优先级为 `--home/--db` > `PERF_EXPLORE_HOME/PERF_EXPLORE_DB` > 默认值；`--db` 单独覆盖数据库位置。临时验证必须同时隔离 home 和 DB，临时文件放在 `~/.tmp`：

```bash
scripts/pex --home "$HOME/.tmp/perf-explore-isolated" \
  --db "$HOME/.tmp/perf-explore-isolated/exploration.sqlite3" init
```

新共享目录使用继承组权限 2770，文件 0660。SQLite 使用 DELETE journal 和 synchronous=FULL；每次短连接（含只读查询）都用 `<db>.lock/owner.json` 原子目录锁串行保护，所有访问方均须遵守该协议。持久性依赖共享存储的原子目录、缓存一致性与落盘保证。

锁等待超过 30 秒明确失败，不按年龄抢锁。崩溃后先核实 owner 的 host/PID 已退出、所有访问方均已停用该锁，再把遗留锁移至 `~/.tmp`，由下一次写连接恢复 SQLite 回滚日志。
