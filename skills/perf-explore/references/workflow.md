# Autonomous microarchitecture exploration

**The final report must be written in Chinese.** Use the [four-part format](#final-report).

**Use the full `0.3cov` score as the standard performance metric for exploration evaluations, candidate ranking and final reports.** Prefer the target repository's standard CI workflow for every baseline and candidate `0.3cov` run, recording each CI run ID or URL and links or absolute paths to its raw artifacts in both the report and the corresponding iteration's `evidence.ci_run`. During local exploration or when CI is unavailable or restricted by cluster node constraints (such as excluding node033 and node035), running the complete `0.3cov` checkpoint list on compliant nodes with the repository's standard runner and official scorer is valid for exploration evaluation; clearly label the result as non-CI `0.3cov`, record the raw runner and score artifacts, and set `evidence.ci_run` to `null`. Small point subsets are only for fast debugging, `OFF == CLEAN` equivalence and mechanism activation checks—never substitute a small-subset average for the `0.3cov` score in final conclusions. Full `1.0cov` evaluations still require the target repository's standard CI workflow.

Find a reproducible net performance gain that can be implemented on the current XiangShan, GEM5 or RTL baseline. Propose explanations, seek counterexamples and design experiments whose results can change the next decision. Respect the user's goals, budget and authorization. Apply this workflow to prefetching, replacement, branch prediction, the front end, the load/store unit, memory dependence prediction, scheduling and back-end execution. Case-specific parameters and historical gains apply only to their original settings.

## Check prior work before framing the question

In a generated task, use the Bash function `ledger` defined above. Otherwise, replace `ledger` in the examples with `skills/perf-explore/scripts/cli.py` from the repository root or its absolute path from another directory. Set `run` to your run ID and replace `/absolute/path` with the directory containing your JSON files.

1. Inspect `git status --short --branch`, `git worktree list --porcelain`, current tasks and active controllers. Protect uncommitted work. If isolation is needed, create a worktree on a conventionally named branch. Keep temporary files under `~/.tmp`. Never simulate on node033 or node035. Use the target repository's resource admission tools for remote execution.
2. Run `ledger query "target module, bottleneck or mechanism"`. Search separately for relevant papers, similar negative results, representative workloads and the current baseline revision. Use `ledger show runs <id>` and `ledger show iterations <id>` to locate originals via `artifact_path`, `log_path` and absolute paths in the evidence. Read the evidence and its applicability conditions first. Treat results from older baselines or different configurations as leads only. The shared home defaults to `/nfs/home/share/perf-explore`. When working from a generated task, use the database bound to that task. The ledger stores structured summaries and leaves raw simulation logs and CSV files in place.
3. If the task specifies a run ID, use `ledger show runs <run>` and keep updating that run. Otherwise, register it immediately with `ledger start --id <run> --title "Research question" --goal "Objective and budget" --worktree <absolute-path>`. Save the returned ID and task file path. Keep the objective, known constraints and open questions in that task file to avoid duplicate plans.

## Identify the bottleneck and estimate the headroom

Before choosing a paper, identify the operation that costs cycles on the critical path and the workloads it affects. Hold the source revision, binary, configuration, reference model (REF), checkpoint and profile, seed, warmup, region of interest (ROI), completion criteria, sample points and weights constant. Build a representative baseline profile.

- Locate the main remaining stalls using weighted cycles per instruction (CPI), retirement stalls from TEA and dispatch pressure from DIP. Inspect key workloads, checkpoints with gains and regressions, and hot program counters (PCs). Check counter definitions, normalization denominators, warmup carry-in and overlap. Take the union of overlapping TEA bits without double counting. Correlation alone cannot establish how many cycles are recoverable.
- Trace the implementation from inputs through training, lookup, decision and application to feedback or recovery. Identify what the baseline already does and what is missing. Frequent events may be off the critical path.
- If the available headroom is unclear, start with a minimal read-only probe, a targeted counterexample or a conditional oracle. State which constraint the oracle removes, which timing constraints remain and whether it uses information unavailable to real hardware. If the bound is small, narrow the scope, change direction or stop. If the bound is large but the candidate is weak, check coverage, timing and cost. A conditional model cannot establish a mathematical upper bound for every implementation.
- Use a small set of representative points only for fast debugging, `OFF == CLEAN` equivalence and confirming mechanism activation or diagnosing a specific bottleneck. Once a candidate is functionally verified and ready to be evaluated or ranked, run the full `0.3cov` checkpoint set with official weights and scoring so decisions and reports rest on the `0.3cov` score rather than a small subset. Keep any small-subset observations strictly labeled as diagnostic.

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
| Headroom is small, guardrails repeatedly fail, the hypothesis is falsified or the budget is exhausted | Mark the result `rejected` or `blocked` and record reusable lessons | Distinguish an ineffective mechanism from insufficient evidence |

Avoid random parameter changes without a diagnosed cause. Use a first regression to guide diagnosis. Continue only with new evidence and remaining budget. When two factors change together, report their joint effect and separate them in the next ablation. Do not assign unsupported shares of the gain to individual factors.

## Record progress and validate the result

Update the ledger at registration, during execution, after each iteration, when identifying a root cause or choosing the next step, and at the final decision or stop. While a batch runs, record the number of completed points, current scope, log paths and blockers. Never present a partial sample as a full result. Read back each update with `ledger show`. Check the latest history and reuse successful points before the next iteration.

Use `running` for work in progress, `completed` for a finished experiment, `promising` for a candidate worth pursuing, `rejected` for a deliberate stop and `blocked` for work that cannot proceed. A completed experiment still needs a separate adoption decision.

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

Evaluate every baseline and candidate for decision or reporting on the complete `0.3cov` checkpoint list and independently recompute the official scores. Retain all negative results and guardrails; never extrapolate a final score from a small subset. Prefer standard CI for `0.3cov`; if run locally on compliant nodes with the repository's standard runner and official scorer, disclose the non-CI provenance and set `evidence.ci_run` to `null`. Reserve `1.0cov` (which always requires standard CI) for formal full-coverage acceptance. Choose the RTL window and sample count independently of the GEM5 settings. For RTL, first verify the actual interfaces, coherence, recovery and cost. Do not automatically make a candidate the default.

## Final report

**The final report must be written in Chinese.** Keep performance counter names, simulator stat names, hardware and TEA/DIP event and state identifiers, register names and configuration parameter names in their original English form. Do not translate these identifiers into Chinese in prose, tables or diagrams. Match the spelling and case in the raw statistics or source code.

Write one standalone Markdown document about the paper and the microarchitecture experiments. Keep PR reviews, tool trials and workflow feedback out of it. Default to `runs/<id>/report.md` and record the absolute report path in the run's `artifact_path`.

Open with a brief blockquote summarizing the decision, key results and evidence limits. Separate the four parts below with horizontal rules. Use bold lead-ins and compact tables for quick reading. Prefer Mermaid diagrams and charts to long explanations.

See the [Chinese IP-CaT report](report-example.md) for an example of the four-part structure, concise prose, Mermaid charts and original English counter names. Its results are specific to that experiment. Use the current run's measurements and replace the placeholder paths with actual artifact paths.

Keep per-input and per-checkpoint tables, verbose audit logs, SHA-256 hashes, host lists and long reproduction scripts in the evidence directory or ledger. End with a brief index of artifacts, CI status and reproduction instructions.

### Part 1: Paper overview and summary

Describe the microarchitectural problem, the key insight and how the design works. Identify the paper's simulator, baseline and workloads. Compare those assumptions with the current XiangShan baseline and explain where the mechanism applies and where it may fail.

### Part 2: Experimental results comparison, area estimate, and timing/implementation risks

- Base performance conclusions and final report scores on the complete `0.3cov` evaluation (all `0.3cov` checkpoints scored with official weights). Prefer standard CI `0.3cov` runs and cite the CI run IDs or URLs, raw logs, configuration, checkpoint list, weights, statistics and score artifacts. If `0.3cov` was run locally on compliant nodes with the repository's standard runner and official scorer (e.g., during local exploration or when CI is blocked by node constraints), clearly mark it as non-CI `0.3cov`, set `evidence.ci_run` to `null`, explain the CI status and provide the CI rerun steps; keep `1.0cov` strictly CI-only. Do not report a small-subset average in place of `0.3cov`.
- Use one row per benchmark for baseline and variant `0.3cov` scores, weighted IPC or CPI and deltas. For example, group all 29 SPEC CPU2006 benchmarks by INT and FP, with group and overall summary rows. Highlight gains and regressions in a chart. Include the weighted or geometric aggregate, its formula, completion counts, controls and any missing points. State revisions, settings, seed, warmup, ROI, weights and correctness checks.
- Estimate state bits, table entries, SRAM/CAM storage, added logic and wiring. Assess timing and critical paths, port contention, power, coherence and recovery. Separate source counts and measurements from estimates and unverified risks.

### Part 3: Detailed mechanism breakdown

Give each implemented mechanism its own subsection. Explain its trigger, data and control flow, code location and switch. Explicitly label every adaptation, filter or guard absent from the paper with the Chinese equivalent of **[Not in paper]** and explain why it was added.

For each mechanism, include a Mermaid or ASCII diagram and measured ablation or incremental performance data against the baseline and immediate parent. Show gains and losses, relate them to counters, and distinguish evidence from hypotheses. If only a joint effect is measured, report that limitation and obtain the missing ablation before attributing individual effects.

### Part 4: Future directions

Tie each proposed experiment to a measured cause, unresolved bottleneck or limitation. Specify prerequisites, expected signals and the criteria for continuing or stopping.

Update the run status, conclusion, lessons and final artifact path. Verify that `ledger query "key failure or successful mechanism"` finds the result. Maintain a single conclusion in the report and its ledger record.
