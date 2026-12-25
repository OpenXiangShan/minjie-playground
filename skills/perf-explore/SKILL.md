---
name: perf-explore
description: Evaluate whether a paper's microarchitectural mechanism improves net performance on XiangShan. Use for GEM5 experiments and optional RTL ports, reusing prior results and checking the evidence before drawing conclusions.
---

# perf-explore

**The final report must be written in Chinese.** Preserve the original English names of performance counters, simulator stats, hardware and TEA/DIP events and states, registers and configuration parameters. Follow the [four-part format](references/workflow.md#final-report) in a standalone Markdown document covering the paper, results and hardware costs, individual mechanisms with ablations, and future directions. Record the conclusion in the ledger and leave adoption to a separate decision.

Use the [IP-CaT example report](references/report-example.md) as a guide to structure, readable prose, charts and English counter names. The numbers apply only to that case. Use your own measurements and actual artifact paths.

**Use the full `0.3cov` score as the standard performance metric for exploration evaluations and final reports.** Prefer running `0.3cov` through the target repository's standard CI workflow and recording the run ID or URL and raw CI artifacts in the report and each iteration's `evidence.ci_run`. During local exploration or when CI is unavailable or restricted by cluster node rules, running the complete `0.3cov` checkpoint list on compliant nodes with the repository's standard runner and official scorer is accepted for exploration evaluation; clearly label the run as non-CI and set `evidence.ci_run` to `null`. Small point subsets are for debugging, `OFF == CLEAN` equivalence and activation checks only—do not use subset scores as the final evaluation score. Full `1.0cov` verification still requires the target repository's standard CI workflow.

Check that the node can see `/nfs/home/share/perf-explore`. Even reads need write access to the database directory for the SQLite directory lock. With read-only access, query a consistent snapshot under `~/.tmp` using both ledger overrides.

Use [perf-analysis](../perf-analysis/) to diagnose performance. Follow the [exploration workflow](references/workflow.md) to search prior work, identify the remaining bottleneck, isolate the paper's key mechanism, design falsifiable experiments and refine the design based on the root cause.

Record each stage immediately with [`skills/perf-explore/scripts/cli.py`](scripts/cli.py). From outside the repository, invoke the script by absolute path. See the [CLI reference](references/cli.md) for commands and fields and the [case studies](references/cases.md) for archived sources and limits on the evidence.

Use the target project's build, simulation and diagnostic tools. Protect uncommitted changes, reuse existing runs and original artifacts, and respect the budget. Keep temporary files under `~/.tmp`. Isolate both `PERF_EXPLORE_HOME` and `PERF_EXPLORE_DB` when testing the CLI. Never run simulations on node033 or node035.
