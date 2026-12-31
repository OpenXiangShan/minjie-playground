# Autonomous microarchitecture exploration

**The final report must be written in Chinese.** Use the [four-part format](#final-report).

Evaluate the net performance of a mechanism on the current XiangShan baseline. Respect the user's goals, budget and authorization. Historical gains apply only to their original settings.

## Completion Gate

**Do not end the exploration, deliver a final conclusion or mark the run `completed` until at least one full `0.3cov` performance evaluation is verified.** Compare the candidate against an unmodified CLEAN baseline. Both arms must pass integrity and DiffTest checks on the same 145/145 SPEC06 checkpoints. Use the official weights and scorer for evaluation and ranking. A valid positive or negative result counts. An incomplete batch has no suite score.

Literature review, static analysis, offline shadow replay and small subsets cannot satisfy the gate. Use subsets only for debugging, `OFF == CLEAN` and activation. If a candidate falls short or hits a stop criterion, fix it or switch to the next mechanism and continue until the gate is met.

The **only early exit** is `blocked` when essential infrastructure, permissions or the environment are unavailable and no workaround exists. Record the exact failure evidence and the condition for resuming. Never mark an incomplete run `completed`.

Prefer target CI and record each arm's run ID or URL and raw artifacts in the report and `evidence.ci_run`. If the branch is unpublished or CI cannot exclude node033 and node035 from builds and workers, use the official runner and scorer on admitted nodes. Label this non-CI `0.3cov`, set `evidence.ci_run` to `null` and record the reason and CI rerun steps. `1.0cov` requires target CI.

## Check prior work before framing the question

In a generated task, use the Bash function `ledger` defined above. Otherwise, replace `ledger` in the examples with `skills/perf-explore/scripts/cli.py` from the repository root or its absolute path from another directory. Set `run` to your run ID and replace `/absolute/path` with the directory containing your JSON files.

1. Inspect `git status --short --branch`, `git worktree list --porcelain`, current tasks and active controllers. Protect uncommitted work. If isolation is needed, create a worktree on a conventionally named branch. Keep temporary files under `~/.tmp`. Never simulate on node033 or node035. Use the target repository's resource admission tools for remote execution.
2. Check [host, worktree and ledger visibility](cli.md#ledger-access). Resume by ID with `ledger show runs <id>` and, if linked, `ledger show papers <id>`. Use short queries like `ledger query FDIP` for discovery. Verify revisions, `artifact_path` and `log_path` before reusing evidence.
3. For new work, register the goal, budget and worktree with `ledger start`. Link a known paper with `--paper-id` or diagnose the bottleneck first and link the paper later with `ledger update run`. Keep the returned run ID and task file.

## Identify the bottleneck and estimate the headroom

Before committing to a mechanism, identify the operation that costs cycles on the critical path and the workloads it affects. Hold the source revision, binary, configuration, reference model (REF), checkpoint and profile, seed, warmup, region of interest (ROI), completion criteria, sample points and weights constant. Build a representative baseline profile.

- Locate the main remaining stalls using weighted cycles per instruction (CPI), retirement stalls from TEA and dispatch pressure from DIP. Inspect key workloads, checkpoints with gains and regressions, and hot program counters (PCs). Check counter definitions, normalization denominators, warmup carry-in and overlap. Take the union of overlapping TEA bits without double counting. Correlation alone cannot establish how many cycles are recoverable.
- Trace the implementation from inputs through training, lookup, decision and application to feedback or recovery. Identify what the baseline already does and what is missing. Frequent events may be off the critical path.
- If the available headroom is unclear, start with a minimal read-only probe, a targeted counterexample or a conditional oracle. State which constraint the oracle removes, which timing constraints remain and whether it uses information unavailable to real hardware. If the bound is small, narrow the scope or change direction. If the bound is large but the candidate is weak, check coverage, timing and cost. A conditional model cannot establish a mathematical upper bound for every implementation.
- Freeze a holdout before tuning. Reserve enough budget for the [Completion Gate](#completion-gate).

Record the profile, headroom estimate and critical-path hypothesis in the current run.

```bash
ledger update run "$run" --data @/absolute/path/diagnosis.json
```

The JSON object can include `bottleneck`, `hypothesis`, `root_cause`, `lessons`, `metrics`, `log_path` and `artifact_path`. Record each change of stage immediately, even while the report is pending.

## Extract the core mechanism and choose a minimum viable prototype (MVP)

Read the original paper and the current implementation. Address four questions.

1. **Core insight.** What information changes which action, at what decision point, and how could that shorten the critical path? Does the insight survive without large tables, complex controllers or a specialized platform?
2. **Assumptions.** Check training signals, address spaces and page boundaries, wait stages, hints between levels, ports and latency, replacement and writeback, coherence, exception recovery and offline labels. Which assumptions hold and which capabilities already exist?
3. **Smallest viable change.** Reuse existing state, feedback and interfaces. Implement one independently switchable mechanism, disabled by default with baseline-equivalent behavior. Drop a mechanism if its required trigger is absent from the source contract. Rewrite it if the idea is useful but the structure is expensive. Label paper reproductions, XiangShan adaptations and original simplifications or hybrids separately.
4. **Interference and cost.** How could prediction or prefetching interact with replacement, downstream queues, bandwidth, dirty writebacks and training routes? Does the gain survive finite capacity, lookup latency and port limits? Report logical state bits, synthesized power, performance and area (PPA), and achieved frequency separately.

Record the insight with `ledger paper --title "Paper title" --path <PDF> --subsystem <module> --insight "Core mechanism, applicability, MVP and conflicts" --survey-status reviewed`. If the original is unavailable, identify the source you used. Metadata alone does not establish a full-text review. Link the returned paper ID to the current run. A simpler design or hybrid derived from the paper is appropriate if the new hypothesis is testable.

Use the adaptation table below to compare three options (keep, drop or rewrite). Implement the option that best distinguishes between competing explanations. Update the table after each experiment to keep the research question in focus.

| Paper action and required information | Baseline capabilities and gaps | Minimal change | Expected counter and cycle changes | Resource conflicts | Falsification and stopping criteria |
|---|---|---|---|---|---|

### Lessons from prior experiments

- **prefetch_squeeze and Berti.** Limited gains from a 17-engine port prompted a fresh look at residual TEA stalls, hot PCs and redundant requests in flight. BertiGo treats region-based deduplication and IP-path context as separate insights. Check whether the current stack has equivalent information. Pick the smallest change to distance, training admission, single-port duplicate detection, context or feedback. Count candidates, admissions, issued requests and timely useful requests separately. Issuing fewer requests alone does not demonstrate a speedup.
- **Two-stage prefetch exploration.** First slice by PC and phase, then replay minimal traces to identify families of residual patterns. Only then design stateful mechanisms, screen them offline and test them in online simulation. Run four-way comparisons and per-engine ablations on different base stacks such as Lite and s25. The severe Page Successor regression warranted removing a harmful branch. An engine that issued nothing on the holdout needed more evidence of coverage.
- **Clean-First, l3-soft-plru and L1D replacement.** Verify that insertion, hit, refill and eviction paths actually trigger at the target level. An inclusive L2 release need not be a new insertion. Examine victim selection, age representation, age updates and port throughput separately. Prefer native pseudo-LRU (PLRU) state. Construct counterexamples for hot clean lines, dirty reuse and stash protection. Hold other factors fixed when testing the WBFull age update. For L1D, recheck the actual hit path, dirty writeback and timing. Five L3 points cannot establish an L1D gain.

Use these examples to select experiments. Set acceptance criteria for the current task independently of historical scores and case parameters. For sources, see `skills/perf-explore/references/cases.md` relative to the MinJie Playground repository root. Search the shared ledger for `prefetch_squeeze`, `Berti` and `Clean-First`.

## Make each iteration falsifiable

Before implementation, record the immediate parent, current bottleneck, one primary hypothesis, variant changes, expected signals and denominators, a falsifying observation, key positive and negative cases, and the budget limit. For example, limiting unproductive dispatches should reduce removals caused by a full queue per thousand instructions (KI) and lower CPI at heavily weighted points. If dispatches decline but critical stalls remain unchanged, the evidence weighs against this being the main bottleneck.

```bash
# Set iteration to a fresh ID and variant to the name of the design under test.
ledger iterate --id "$iteration" --run "$run" --variant "$variant" \
  --hypothesis "Falsifiable explanation of the mechanism" --expect "Expected metrics, counterexamples and validation scope"
# For the next variant, use a fresh ID and add --parent <iteration> to preserve lineage.
```

Use the target project's build, unit test, simulation, CI and diagnostic commands. Retain command records and raw evidence. The ledger preserves shared history. The target project controls execution and acceptance. Verify correctness, equivalence with the feature off and the neutrality of instrumentation before ranking candidates. Reuse existing runs and successful points to avoid duplicate jobs.

## Platform checks

Run CLEAN, OFF (patch disabled) and ON (same patch enabled) with matching inputs, seed, REF and measurement window. Require successful termination, complete statistics and DiffTest enabled with zero mismatches at every point. Require identical cycles, instructions and common simulated counters for CLEAN and OFF. Confirm actual ON actions on a stress point and none in OFF.

- **GEM5.** Check `m5out/config.ini`, NEMU REF and the final exit reason. For a two-phase KMHv3 run, require `a thread reached the max instruction count` and two complete `m5out/stats.txt` dumps. Check `system.cpu.committedInsts` in both. Use the second dump for ROI metrics and account for warmup state separately.
- **RTL.** Use the target RTL runner, REF, completion criteria and ROI. For two-phase `simulator_err.txt` counters, verify the reset boundary before using the second occurrence. Follow the [RTL IPC guide](../../perf-analysis/workflow-ipc-compare-en.md) and check wiring, recovery and coherence.

## Diagnose disappointing results in order

### A. Is the implementation correct and active?

- Check counters and code paths for the configuration switch, instance wiring, training inputs and phases, lookups, hits, actual application and feedback. Confirm that the counters come from the correct ROI dump and that denominators and completion criteria match.
- If the mechanism never triggers, fix the wiring, inputs, threshold or timing first. Then run a targeted stress case. Trace a successful lookup through to its effect on execution. Training alone can yield zero cycle savings if the mechanism never acts.
- Isolate and fix failed runs, panics, DiffTest errors and any divergence with the feature off. Validate each variant independently and confirm that the probes themselves leave behavior unchanged.

### B. Where do gains and regressions come from?

Break down weighted contributions by workload and checkpoint. Trace both extremes to the PC, request or event timeline. Compare with both the original baseline and the immediate parent. Check for the following effects.

- Low coverage or accuracy, early or late arrivals, phase changes and delayed feedback.
- Cache pollution, contention for miss status holding registers (MSHRs), prefetch queues (PFQs), ports or bandwidth, displaced critical requests, extra lookups and serialized waits.
- Dirty victim and writeback costs, eviction of hot clean lines or stashed lines, PLRU age representation and update timing.
- Conflicts with baseline prefetching or replacement, hints between levels, training or issue routes, recovery and downstream mechanisms.
- Warmup carry-in, trace divergence, mismatched seeds or windows and inconsistent measurement definitions.

If misses, replays or violations fall without a speedup, check whether more expensive stalls or recovery consumed the savings. Preserve counterexamples where counts improve but CPI worsens. Investigate each outlier on its own evidence.

### C. Choose the next experiment and its decision criterion

| Evidence | Next action | When to stop or change direction |
|---|---|---|
| The path is inactive or measurement is wrong | Fix the implementation, configuration or measurement and verify activation with a targeted test | Drop the mechanism if the baseline lacks the required contract |
| The mechanism works locally and a monotonic trend suggests a parameter mismatch | Test a small, bounded range of thresholds, distances or capacities | Stop sweeping when the metrics no longer support the trend |
| Redundancy, pollution or false triggers overwhelm useful actions | Revise triggers, admission, filtering, cancellation and feedback | Regroup the cases if useful coverage also disappears |
| Simple filters cannot distinguish patterns and a real bottleneck remains | Classify residual patterns and replay minimal cases, then design finite-state mechanisms and screen them online | Reject candidates whose offline accuracy fails to yield cycle savings |
| The idea holds but data timing, age representation or cost is a poor fit | Use an earlier legal data source or rewrite with native structures while retaining the key action | Stop if realistic port or latency limits erase the gain |
| A mechanism helps alone but hurts in combination | Hold other factors fixed, run four-way, orthogonal or leave-one-out ablations, and inspect routing and shared resources | Remove complexity that adds no stable marginal gain |
| Headroom is small, guardrails repeatedly fail or the hypothesis is falsified | Mark the candidate `rejected` and record the cause | Move to the next mechanism if the gate is unmet |

Avoid random parameter changes without a diagnosed cause. Use a first regression to guide diagnosis. Respect the authorized budget. Request more resources if needed and keep the run open. When two factors change together, report their joint effect and separate them in the next ablation. Do not assign unsupported shares of the gain to individual factors.

## Record progress and validate the result

Update the ledger at registration, during execution, after each iteration, when identifying a root cause or choosing the next step, and at the final decision or stop. While a batch runs, record the number of completed points, current scope, log paths and blockers. Never present a partial sample as a full result. Read back each update with `ledger show`. Check the latest history and reuse successful points before the next iteration.

Keep the run `running` while evaluating candidates. Use `promising` or `rejected` for individual iterations. Apply the [Completion Gate](#completion-gate) to `completed` and `blocked`. Adoption is a separate decision.

```bash
ledger update iteration "$iteration" --data @/absolute/path/result.json
```

Use the following result structure as a guide. Express ratios as decimal fractions and use `null` for unmeasured values.

```json
{
  "status": "promising",
  "root_cause": "What the evidence supports or refutes and what remains unattributed",
  "lessons": "Applicable conditions, pitfalls, next experiment and stopping criteria",
  "metrics": {
    "gain": 0.012, "worst_gain": -0.008,
    "scope": "0.3cov", "unit": "ratio",
    "workload_gains": {"representative gain": 0.03, "representative regression": -0.008},
    "identity": {"baseline": "revision/receipt", "candidate": "revision/receipt", "seed": 1, "window": "actual ROI"},
    "cost": {"state_bits": 0, "physical_ppa": null}
  },
  "evidence": {"commands": "/absolute/path/commands", "audit": "/absolute/path/audit", "ci_run": null},
  "worktree": "/absolute/path/worktree", "artifact_path": "/absolute/path/artifacts", "log_path": "/absolute/path/logs"
}
```

Independently recompute the official scores. Report wins, losses and ties by program and checkpoint, the worst regressions and the share of gains from leading programs. Recompute without the Top-1 and Top-3 positive contributors separately, naming exclusions, remaining counts and weights. Keep the same aggregation rule and label these as sensitivity checks. Investigate reversals before adoption.

## Final report

**The final report must be written in Chinese.** Keep performance counter names, simulator stat names, hardware and TEA/DIP event and state identifiers, register names and configuration parameter names in their original English form. Do not translate these identifiers into Chinese in prose, tables or diagrams. Match the spelling and case in the raw statistics or source code.

Write one standalone Markdown document about the paper and the microarchitecture experiments. Keep PR reviews, tool trials and workflow feedback out of it. Default to `runs/<id>/report.md` and record the absolute report path in the run's `artifact_path`.

Open with a brief decision, results and evidence limits. Separate the four parts with horizontal rules. Use the four Chinese evidence tags in the [IP-CaT example](report-example.md) for measurements, source inspection, estimates pending validation and inferences pending validation. Mark unknowns explicitly. Render and inspect Mermaid diagrams before delivery.

Keep per-input and per-checkpoint tables, verbose audit logs, SHA-256 hashes, host lists and long reproduction scripts in the evidence directory or ledger. End with a brief index of artifacts, CI status and reproduction instructions.

### Part 1: Paper overview and summary

Describe the microarchitectural problem, the key insight and how the design works. Identify the paper's simulator, baseline and workloads. Compare those assumptions with the current XiangShan baseline and explain where the mechanism applies and where it may fail.

### Part 2: Experimental results comparison, area estimate, and timing/implementation risks

- Report both `0.3cov` scores, formula, weights, controls, completion counts, correctness and sensitivity checks. Distinguish score/GHz from IPC.
- Use **one Excel-style SPEC06 table** for all 29 programs in official order (12 INT, 17 FP, group and total summaries). Never split INT and FP into separate charts. Generate the baseline, candidate and delta columns from unrounded data with `xpf plot-spec`. Keep one `SPEC06_EXCEL_TABLE_START` / `SPEC06_EXCEL_TABLE_END` pair and link the PNG, XLSX and Lake HTML alongside it.
- Estimate state bits, table entries, SRAM/CAM storage, added logic and wiring. Assess timing and critical paths, port contention, power, coherence and recovery. Separate source counts and measurements from estimates and unverified risks.

### Part 3: Detailed mechanism breakdown

Give each implemented mechanism its own subsection. Explain its trigger, data and control flow, code location and switch. Explicitly label every adaptation, filter or guard absent from the paper with the Chinese equivalent of **[Not in paper]** and explain why it was added.

For each mechanism, include a Mermaid diagram and measured ablations against the baseline and immediate parent. Trace a win and a loss from activation through counters and stalls to cycles. Identify missing cases or ablations and attribute only effects the measurements isolate.

### Part 4: Future directions

Tie each proposed experiment to a measured cause, unresolved bottleneck or limitation. Specify prerequisites, expected signals and the criteria for continuing or stopping.

Include an engineering provenance table with one row per arm. Record repository, branch, measured commit, patch, configuration, PR, CI run, commands and raw artifacts. Verify remote refs, PR scope, CI inputs, status and scores. Never invent branches, commits, PRs, links, pushes or CI results. Mark local, non-CI and unverified items explicitly.

Update the run status, conclusion, lessons and final artifact path. Verify with `ledger show runs "$run"` and a short mechanism query. Maintain a single conclusion in the report and its ledger record.

### Publish verified configurations

For single-core KMHv3 SPEC06, prepare [Feature publication](cli.md#feature-publication) before the final update. Preserve the run's provenance and select one iteration per distinct measured configuration. Include meaningful regressions, ablations and extensions. Identify the recommended configuration in its title. Keep OFF, equivalent controls and repeat runs as supporting evidence only.

```bash
ledger update run "$run" --data @/absolute/path/completed.json
ledger show runs "$run"
```

With `PERF_EXPLORE_FEATURE_DB` set, check the returned `feature_sync` status and variants. When publishing a site, query the deployed catalog by run ID, open a variant and check its CLEAN baseline and 29 program results. If publication fails, record the error and retry with `ledger sync "$run"`. A completed ledger record alone does not confirm publication.
