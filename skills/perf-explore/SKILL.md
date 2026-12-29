---
name: perf-explore
description: Evaluate whether a paper's microarchitectural mechanism improves net performance on XiangShan. Use for GEM5 experiments and optional RTL ports, reusing prior results and checking the evidence before drawing conclusions.
---

# perf-explore

**The final report must be written in Chinese.** Preserve the original English names of performance counters, simulator stats, hardware and TEA/DIP events and states, registers and configuration parameters. Follow the [four-part format](references/workflow.md#final-report) in a standalone Markdown document covering the paper, results and hardware costs, individual mechanisms with ablations, and future directions. Record the conclusion in the ledger and leave adoption to a separate decision.

Use the [IP-CaT example report](references/report-example.md) as a guide to structure, readable prose, charts and English counter names. The numbers apply only to that case. Use your own measurements and actual artifact paths.

Evaluate and rank candidates on **full `0.3cov` (145 checkpoints, official weights and scorer)**. Prefer target CI. If the branch is unpublished or CI cannot exclude node033 and node035, use the target runner and scorer on compliant nodes, label the result non-CI and record `evidence.ci_run: null`. Reserve subsets for debugging, `OFF == CLEAN` and activation. `1.0cov` requires target CI.

Before the first query and on resume, verify host, worktree and ledger visibility. `open27` has lacked the shared mount. See [read permissions and snapshots](references/cli.md#ledger-access). Only writers need the directory lock. Resume by ID with `show`. Use short keywords for discovery.

Follow the [workflow](references/workflow.md) and [GEM5 and RTL checks](references/workflow.md#platform-checks) before interpreting counters. The [perf-analysis notes](../perf-analysis/) focus on RTL. Use GEM5 native dumps for GEM5.

For a final report, follow [the reporting rules](references/workflow.md#final-report) for the single Excel-style SPEC06 table (`xpf plot-spec`), rendered Mermaid diagrams, evidence labels, Top-1 and Top-3 exclusions and verified CI, branch, PR and commit history.

Record each stage immediately with [`skills/perf-explore/scripts/cli.py`](scripts/cli.py). From outside the repository, invoke the script by absolute path. See the [CLI reference](references/cli.md) for commands and fields and the [case studies](references/cases.md) for archived sources and limits on the evidence.

Use the target project's build, simulation and diagnostic tools. Protect uncommitted changes, reuse existing runs and original artifacts, and respect the budget. Keep temporary files under `~/.tmp`. Isolate both `PERF_EXPLORE_HOME` and `PERF_EXPLORE_DB` when testing the CLI. Never run simulations on node033 or node035.
