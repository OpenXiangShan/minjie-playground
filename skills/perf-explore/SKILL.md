---
name: perf-explore
description: Evaluate whether a paper's microarchitectural mechanism improves net performance on XiangShan. Use for GEM5 experiments and optional RTL ports, reusing prior results and checking the evidence before drawing conclusions.
---

# perf-explore

**The final report must be written in Chinese.** Preserve the original English names of performance counters, simulator stats, hardware and TEA/DIP events and states, registers and configuration parameters. Follow the [four-part format](references/workflow.md#final-report) in a standalone Markdown document covering the paper, results and hardware costs, individual mechanisms with ablations, and future directions. Record the conclusion in the ledger and leave adoption to a separate decision.

Use the [IP-CaT example report](references/report-example.md) as a guide to structure, readable prose, charts and English counter names. The numbers apply only to that case. Use your own measurements and actual artifact paths.

## Completion Gate

**Never end the exploration or mark it `completed` until at least one full `0.3cov` evaluation passes integrity and DiffTest checks against a clean baseline** (145/145 checkpoints per arm, official weights and scorer). Positive and negative results both count.

Literature review, static analysis, offline shadow replay and small samples cannot satisfy the gate. Use subsets only for debugging, `OFF == CLEAN` and activation. If a candidate fails or hits a stop criterion, fix it or try another mechanism until the gate is met. The only early exit is `blocked` for an infrastructure, permission or environment failure with no workaround. Record exact evidence and the condition for resuming.

## Workflow

Check [host, worktree and ledger access](references/cli.md#ledger-access) before querying. Only writers need the directory lock. Resume by ID with `show`.

Follow the [evaluation and CI rules](references/workflow.md#completion-gate) and [platform checks](references/workflow.md#platform-checks). Use native GEM5 statistics or the [perf-analysis](../perf-analysis/) RTL guides as appropriate.

Record each stage immediately with [`skills/perf-explore/scripts/cli.py`](scripts/cli.py). From outside the repository, invoke the script by absolute path. See the [CLI reference](references/cli.md) for commands and fields and the [case studies](references/cases.md) for archived sources and limits on the evidence.

When closing a KMHv3 SPEC06 run, follow [Feature publication](references/cli.md#feature-publication). With a configured Feature database, include the measured variants in the final ledger update and verify the returned sync receipt and dashboard. Keep adoption separate.

Use the target project's build, simulation and diagnostic tools. Protect uncommitted changes, reuse existing runs and original artifacts, and respect the budget. Keep temporary files under `~/.tmp`. Isolate both `PERF_EXPLORE_HOME` and `PERF_EXPLORE_DB` when testing the CLI. Never run simulations on node033 or node035.
