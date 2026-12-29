# Autonomous microarchitecture exploration

**The final report must be written in Chinese.** Use the [four-part format](#final-report).

**Evaluate, rank and report using the full SPEC06 `0.3cov` score** (145/145 valid checkpoints per arm, official weights and scoring). Use subsets only for debugging, `OFF == CLEAN` and activation. An incomplete batch has no suite score.

- Prefer the target repository's standard CI. Record the run ID or URL and raw artifacts for each arm in the report and iteration `evidence.ci_run`. Check build runners and distributed workers before dispatch. Never schedule on `node033` or `node035`.
- If the branch is unpublished or CI cannot guarantee those exclusions, run all 145 points on admitted nodes using the repository's official runner and scorer. Label this non-CI `0.3cov`, set `evidence.ci_run` to `null` and record the reason, commands, manifest, weights, raw output and CI rerun instructions.
- `1.0cov` always requires target CI. If that CI cannot comply, mark it blocked.

Find a reproducible net performance gain that can be implemented on the current XiangShan, GEM5 or RTL baseline. Propose explanations, seek counterexamples and design experiments whose results can change the next decision. Respect the user's goals, budget and authorization. Apply this workflow to prefetching, replacement, branch prediction, the front end, the load/store unit, memory dependence prediction, scheduling and back-end execution. Case-specific parameters and historical gains apply only to their original settings.

## Check prior work before framing the question

In a generated task, use the Bash function `ledger` defined above. Otherwise, replace `ledger` in the examples with `skills/perf-explore/scripts/cli.py` from the repository root or its absolute path from another directory. Set `run` to your run ID and replace `/absolute/path` with the directory containing your JSON files.

1. Inspect `git status --short --branch`, `git worktree list --porcelain`, current tasks and active controllers. Protect uncommitted work. If isolation is needed, create a worktree on a conventionally named branch. Keep temporary files under `~/.tmp`. Never simulate on node033 or node035. Use the target repository's resource admission tools for remote execution.
2. Verify `hostname -s`, the worktree revision and the bound database path before querying or resuming. `open27` has lacked `/nfs/home/share/perf-explore`. Check the mount on an admitted compute node such as `node030`. Reads need a readable database and SQLite locking. Writes also need directory permissions for `<db>.lock`. If locking is unreliable, use a consistent offline snapshot under `~/.tmp` with both ledger overrides.
3. For an existing task, resume with `ledger show runs <id>` and `ledger show papers <paper-id>` when linked. Read current records even if the saved task describes an older hypothesis. For discovery use separate short queries such as `ledger query FDIP` and `ledger query rejected`. Check the revision, original logs, and archived sources before reusing results.
4. Choose one entry path. With a paper, use `ledger paper` then `ledger start --paper-id <returned-id> --title ... --goal ...` and diagnose the baseline. Starting from a bottleneck, use `ledger start --title ... --goal ...`, diagnose, register the paper and link it with `ledger update run "$run" --data '{"paper_id":"returned-id"}'`. Supply the worktree and budget. Keep updating the returned run and task file.

## Identify the bottleneck and estimate the headroom

Before committing to a mechanism, identify the operation that costs cycles on the critical path and the workloads it affects. Hold the source revision, binary, configuration, reference model (REF), checkpoint and profile, seed, warmup, region of interest (ROI), completion criteria, sample points and weights constant. Build a representative baseline profile.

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

## Platform checks

**GEM5.** Start with one checkpoint using the target build and profile. This diagnostic example follows XS-GEM5 KMHv3 with a single-core dedup NEMU REF. Set absolute paths for `GEM5_ROOT`, `CPT`, `REF` and `BIN`, check the revision's flags, and supply `--gcpt-restorer` for profiles without an embedded restorer. Use fresh output directories per arm. The fixed-seed driver runs inside GEM5.

```bash
(
  set -eu
  case "$(hostname -s)" in node033|node035) exit 1 ;; esac
  export GEM5_ROOT GCBV_REF_SO="$REF" TMPDIR="$HOME/.tmp" PYTHONDONTWRITEBYTECODE=1
  mkdir -p "$TMPDIR"
  out=$(mktemp -d "$TMPDIR/kmhv3.XXXXXXXX")
  echo "$out"
  cd "$out"
  cat > driver.py <<'DRIVER'
import os, runpy, sys
from _m5 import core
core.seedRandom(1)
configs = os.path.join(os.environ["GEM5_ROOT"], "configs")
sys.path.insert(0, configs)
runpy.run_path(os.path.join(configs, "example", "kmhv3.py"), run_name="__m5_main__")
DRIVER
  "$BIN" --outdir="$out/m5out" "$out/driver.py" \
    --generic-rv-cpt="$CPT" --difftest-ref-so="$REF" --enable-difftest --enable-mem-dedup \
    --dramsim3-ini="$GEM5_ROOT/ext/dramsim3/xiangshan_configs/xiangshan_DDR4_8Gb_x8_3200_2ch.ini" \
    --warmup-insts-no-switch=2000000 --maxinsts=6000000 --enable-fdip >run.log 2>&1
)
```

1. Record the command, exit status, hashes, seed and `m5out/config.ini`. Require exit 0, final `a thread reached the max instruction count`, NEMU DiffTest enabled with the intended REF, zero mismatches and no panic, fatal error or assertion. Startup banners and `GOOD TRAP` cannot establish this terminal condition.
2. Require two complete `m5out/stats.txt` dumps (warmup + ROI). Check `system.cpu.committedInsts` in both, allowing for retirement granularity. Here 6M is the total cap, leaving about 4M after 2M warmup. Use only the second dump for ROI cycles, CPI and TEA/DIP analysis. Track warmup actions separately because state carries over.
3. Run CLEAN (unmodified), OFF (patched, disabled), and ON (same patched binary, enabled) with matching inputs and seed. Require zero drift between CLEAN and OFF in cycles, instructions and all common simulated counters in both dumps. Document exclusions such as `host*` and new probes. Check observer neutrality too.
4. Verify prerequisites in every arm. For IP-CaT, keep `--enable-fdip` in all three, add the tested switch only to ON and check per-slice `instPrefetchFills` against `npipApplied`. Require no OFF applications and actual ON actions on a stress point. A zero-action experiment cannot rank a mechanism.

A diagnostic iteration payload can be as small as `{"metrics":{"scope":"debug","seed":1,"gain":null},"evidence":{"ci_run":null,"log":"/absolute/path/run.log"}}`. Replace the path and attach the two dumps and equivalence audit.

**RTL.** Use the target RTL runner, matching REF, workload, configuration and hardware-specific completion checks. Verify DiffTest and the measured interval independently. For two-phase `simulator_err.txt` counters, compare the second occurrence after confirming the reset boundary. See the [RTL IPC guide](../../perf-analysis/workflow-ipc-compare-en.md). Check signal wiring, recovery, coherence, ports and timing before interpreting gains.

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

Independently recompute the official scores. Freeze a holdout before tuning. Report wins, losses and ties at program and checkpoint level, the worst program and slice, and concentration of positive contributions. Remove the Top-1 and Top-3 positive contributors in turn and recompute on the remaining programs with the same aggregation rule. Name the exclusions, denominator and weights. Label these sensitivity checks separately. If the gain reverses or a holdout collapses, investigate before promotion. Constable gained 0.95% on 14 screening points and lost 13.01% on four held-out points. Neither subset establishes a suite result. Preserve negative results and leave adoption to a separate decision.

## Final report

**The final report must be written in Chinese.** Keep performance counter names, simulator stat names, hardware and TEA/DIP event and state identifiers, register names and configuration parameter names in their original English form. Do not translate these identifiers into Chinese in prose, tables or diagrams. Match the spelling and case in the raw statistics or source code.

Write one standalone Markdown document about the paper and the microarchitecture experiments. Keep PR reviews, tool trials and workflow feedback out of it. Default to `runs/<id>/report.md` and record the absolute report path in the run's `artifact_path`.

Open with a brief blockquote summarizing the decision, key results and evidence limits. Separate the four parts below with horizontal rules. Use compact tables. Apply the four literal Chinese evidence tags from the [example](report-example.md) to distinguish measurement, source inspection, estimates pending validation and inferences pending validation. Mark unknowns explicitly.

Render each native Mermaid chart before delivery. Use `flowchart` for the mechanism and `xychart-beta` for representative gains, losses, ablations and slice contributions. Include units and a `y=0` line with one zero per category. Inspect the SVG for overlapping or clipped labels and check axis ranges. Use at least three diagrams in full reports and two in diagnostic reports.

See the [Chinese IP-CaT report](report-example.md) for an example of the four-part structure, concise prose, Mermaid charts and original English counter names. Its results are specific to that experiment. Use the current run's measurements and cite actual artifact paths.

Keep per-input and per-checkpoint tables, verbose audit logs, SHA-256 hashes, host lists and long reproduction scripts in the evidence directory or ledger. End with a brief index of artifacts, CI status and reproduction instructions.

### Part 1: Paper overview and summary

Describe the microarchitectural problem, the key insight and how the design works. Identify the paper's simulator, baseline and workloads. Compare those assumptions with the current XiangShan baseline and explain where the mechanism applies and where it may fail.

### Part 2: Experimental results comparison, area estimate, and timing/implementation risks

- Report the full `0.3cov` score, controls, completion counts, formula, weights, CI status and sensitivity checks above. Distinguish score/GHz from IPC. In a diagnostic report show only measured entries and identify missing evidence. Never infer missing values.
- Use **one Excel-style four-column table** for the final baseline and candidate, in official order (12 INT, 17 FP, INT/FP/Total summaries). Never split the 29 SPEC06 items into two vertical INT/FP `xychart-beta` bar charts. Keep a measured subset in one table too.
- Use the separate `xs-paper-flow` tool (`xpf` or its `scripts/xpf` entry point) with one unrounded input. See its `docs/report_standard.md`. Supply `metric` (`score` or `ipc`), platform, scope, points, baseline, candidate, verified `base_ref`, `opt_ref`, run and `rows` with `name`, `base` and `opt`. Check official summaries against the archive. Keep the workbook formulas and signed data bars.

```bash
xpf plot-spec spec.json --out-png spec.png --out-xlsx spec.xlsx \
  --out-lake-html spec.html --out-md spec.md
```

- Keep one `<!-- SPEC06_EXCEL_TABLE_START -->` / `<!-- SPEC06_EXCEL_TABLE_END -->` pair. Index the PNG, XLSX and Lake HTML outside it. For an authorized Yuque publication, replace only the anchored region in a publishing copy with the checked Lake table or uploaded PNG. Retain native Mermaid, verify the rendered result and links, and keep local paths and relative Markdown links out of online embeds. Preparing files grants no permission to publish.
- Estimate state bits, table entries, SRAM/CAM storage, added logic and wiring. Assess timing and critical paths, port contention, power, coherence and recovery. Separate source counts and measurements from estimates and unverified risks.

### Part 3: Detailed mechanism breakdown

Give each implemented mechanism its own subsection. Explain its trigger, data and control flow, code location and switch. Explicitly label every adaptation, filter or guard absent from the paper with the Chinese equivalent of **[Not in paper]** and explain why it was added.

Trace at least one positive and one negative case from actual activation through counter changes and critical stalls to cycles and performance. If a sign is absent, document the gap and avoid inventing examples. For each mechanism, include a Mermaid diagram and measured ablation or incremental performance data against the baseline and immediate parent. Show gains and losses, relate them to counters, and distinguish evidence from hypotheses. If only a joint effect is measured, report that limitation and obtain the missing ablation before attributing individual effects.

### Part 4: Future directions

Tie each proposed experiment to a measured cause, unresolved bottleneck or limitation. Specify prerequisites, expected signals and the criteria for continuing or stopping.

Include a mandatory engineering provenance table here or in the opening summary, one row per baseline and candidate. Record the repository, branch, measured commit, patch/configuration, PR, CI run ID and raw artifact paths. Verify links against remote refs, PR scope and CI inputs, terminal status and scores. Separate workflow revisions and later cleanup commits from measured code. Never fabricate links, IDs, pushes, PRs or CI results. Mark local-only, non-CI and unverified items explicitly with archive paths.

Update the run status, conclusion, lessons and final artifact path. Verify with `ledger show runs "$run"` and a short mechanism query. Maintain a single conclusion in the report and its ledger record.
