# perf-explore CLI

Use [`skills/perf-explore/scripts/cli.py`](../scripts/cli.py) to record papers and experiments in the shared ledger. The CLI requires Python 3.11+ and uses only the standard library. The agent makes research decisions using the [exploration workflow](workflow.md) and [perf-analysis](../../perf-analysis/). Use the target project's tools for builds, simulations and performance diagnosis.

**The final report must be written in Chinese.** Preserve the original English names of performance counters, simulator stats, hardware and TEA/DIP events and states, registers and configuration parameters. Follow the [four-part report format](workflow.md#final-report). Use all 145 `0.3cov` checkpoints with official weights for evaluation, ranking and final scores. Follow the [CI rules](workflow.md) for both arms.

## Ledger access

Before the first query or resuming a task, check `hostname -s`, `git worktree list --porcelain`, the actual revision and read access to the task's database. The default is `/nfs/home/share/perf-explore/exploration.sqlite3`. The mount was missing on `open27` and visible on `node029`, `node030` and `node031`. Verify on the current host. Identical path strings can refer to different worktrees. Never initialize a replacement for a missing mount.

`query`, `list`, `show` and `stats` open an existing database with `mode=ro` in a SQLite read transaction. They create no directories, owner files or directory locks. Live access requires coherent SQLite byte-range locks across clients. Writers, including `init`, require write permission beside the database for the journal and `<db>.lock/`, plus write access to any artifact directories.

If live locking is unreliable, have the owner quiesce all writers on a mounted host and confirm the DELETE journal is clean. Copy only while idle with no pending recovery. Compare the source SHA-256 before and after copying and verify the copy. Transfer the verified snapshot if needed. Use both overrides and read commands only, for example in a subshell after the snapshot is available:

```bash
(
  export PERF_EXPLORE_HOME="$HOME/.tmp/perf-snapshot"
  export PERF_EXPLORE_DB="$PERF_EXPLORE_HOME/exploration.sqlite3"
  skills/perf-explore/scripts/cli.py stats
)
```

## Everyday use

Run the examples from the repository root. From any other directory, invoke the script by absolute path. It loads `store.py` from its own directory without creating a local `__pycache__`. Put the global `--home` and `--db` options before the subcommand.

Resume by ID with `show runs <id>` and, when linked, `show papers <id>`. For new work, search with short terms, then choose **one** of the following paths.

```bash
ledger() { skills/perf-explore/scripts/cli.py "$@"; }
ledger query cache

# Paper first. Set paper_id to the ID returned by paper.
ledger paper --title "Paper title" --path /absolute/path/paper.pdf --subsystem cache
ledger start --id cache-study --paper-id "$paper_id" --title "Cache study" --goal "Test the paper"

# Bottleneck first. Diagnose before registering and linking the paper.
ledger start --id cache-study --title "Cache study" --goal "Locate residual stalls"
ledger paper --title "Paper title" --path /absolute/path/paper.pdf --insight "Core mechanism and conflicts"
ledger update run cache-study --data '{"paper_id":"returned-id"}'
```

Continue either path with the same run ID.

```bash
skills/perf-explore/scripts/cli.py iterate --id cache-v1 --run cache-study --variant D2 \
  --hypothesis "Partitioning reduces bank conflicts" --expect "Both replays/KI and CPI fall at representative points"
skills/perf-explore/scripts/cli.py update iteration cache-v1 --data @/absolute/path/result.json
skills/perf-explore/scripts/cli.py update run cache-study --data '{"status":"completed","lessons":"Applicable conditions, pitfalls and next steps"}'
skills/perf-explore/scripts/cli.py list papers --limit 100 --offset 0
skills/perf-explore/scripts/cli.py list iterations --run cache-study
skills/perf-explore/scripts/cli.py show runs cache-study
skills/perf-explore/scripts/cli.py stats
```

The nine subcommands are `init`, `stats`, `paper`, `start`, `iterate`, `update`, `list`, `query` and `show`. Run `skills/perf-explore/scripts/cli.py <command> --help` for details. `init` initializes or checks the schema. Queries open an existing SQLite database in read-only mode.

- `paper --path` copies a local paper to `papers/<sha256>.<ext>`, verifies the content, deduplicates by hash and accumulates unique absolute paths in `metadata_json.source_paths`. The legacy `source_path` is the latest import. Reuse the same explicit ID if supplied. Omit `--path` for metadata alone. Link the returned paper ID to a run with `start --paper-id` or `update run --data`.
- `start` records the run immediately and creates `runs/<id>/ai_task.md` with the full [workflow](workflow.md), actual home and database, run ID, goal, bottleneck and worktree. It leaves an existing task file intact.
- Give each new variant a fresh ID and specify `iterate --parent <iteration-id>`. Runs also support `--parent`. Repeating an update with identical values creates no additional event.

## Records and queries

`update` accepts a JSON object or `@/absolute/path/to/file.json` via `--data`. Use **`provenance` for runs** and **`evidence` for iterations**.

| Table | Writable fields for `update` |
| --- | --- |
| `papers` | `title`, `local_path`, `insight`, `subsystem`, `survey_status`, `metadata` |
| `runs` | `paper_id`, `parent_id`, `title`, `goal`, `bottleneck`, `hypothesis`, `status`, `root_cause`, `lessons`, `worktree`, `artifact_path`, `log_path`, `metrics`, `provenance` |
| `iterations` | `parent_id`, `variant`, `hypothesis`, `expected_observation`, `bottleneck`, `status`, `root_cause`, `lessons`, `worktree`, `artifact_path`, `log_path`, `metrics`, `evidence` |

IDs, iteration membership (`run_id`) and timestamps are fixed or managed by the ledger. `show` returns JSON fields with the `_json` suffix. Read, decode and merge those fields before updating them because each update replaces the entire field. Store the CI run ID or URL and raw artifact locations under the iteration's `evidence.ci_run`. Use `null` there for local or non-CI runs.

For example, `show` can return `"metrics_json":"{\"seed\":1}"`. Decode that string and merge the new key before submitting the entire object. Coordinate concurrent edits to the same field.

```bash
patch=$(ledger show runs cache-study | python3 -c '
import json, sys
metrics = json.loads(json.load(sys.stdin)["metrics_json"])
metrics["scope"] = "debug"
print(json.dumps({"metrics": metrics}))') &&
ledger update run cache-study --data "$patch"
```

Use absolute paths and UTC timestamps. Express gains as decimal fractions and use `null` for unmeasured values. Record the scope, baseline, candidate, seed, region of interest (ROI), sample points and weights.

Valid statuses are `running`, `completed`, `promising`, `rejected` and `blocked`. A `completed` experiment has finished. Adoption requires separate acceptance evidence. Foreign keys and lineage checks prevent dangling references, parent iterations from other runs and cycles.

`list` defaults to 100 rows per page. `query` matches a contiguous substring within one current field, excluding event history. A long phrase can stop matching after an edit. Try separate keywords or use the IDs above. A zero-match hint goes to stderr, leaving JSON stdout unchanged. For exact `log_path` or `artifact_path` matches in local `references/board-*/sources.tsv` indexes, query results also include `archive_paths`. Check the host and SHA-256 in the index before reuse. `query` defaults to 50 rows per table and searches text fields across papers, runs and iterations, including JSON summaries, metrics and paths to original evidence. Set `--limit` to 1–1000 and use `--offset` for pagination.

## Repository and shared storage

The [skill](../SKILL.md) links to the [workflow](workflow.md) and [case studies](cases.md), which explain the methodology and the limits of the evidence. [cli.py](../scripts/cli.py) handles commands and paper imports. [store.py](../scripts/store.py) manages SQLite and directory locks.

The default shared home is `/nfs/home/share/perf-explore/`.

```text
exploration.sqlite3        papers, runs, iterations, events, imports (schema v2)
papers/<sha256>.<ext>      Original papers and extracted text
references/                Archived reports and evidence snapshots
runs/<id>/ai_task.md       Exploration task with the embedded workflow
```

The `imports` table retains existing source receipts for compatibility with the shared schema. Routine commands write only core records and events. The ledger points to original simulation artifacts in place. The shared home holds the archived case references.

Command-line options (`--home`, `--db`) take precedence over environment variables (`PERF_EXPLORE_HOME`, `PERF_EXPLORE_DB`), which take precedence over defaults. `--db` overrides only the database location. For temporary checks, isolate both paths under `~/.tmp`.

```bash
skills/perf-explore/scripts/cli.py --home "$HOME/.tmp/perf-explore-isolated" \
  --db "$HOME/.tmp/perf-explore-isolated/exploration.sqlite3" init
```

New shared directories use mode `2770` to inherit the group. Shared files use `0660`. SQLite uses a DELETE journal and `synchronous=FULL`. Each writer acquires the lock by atomically creating `<db>.lock/` and records its owner in `owner.json`. Readers use SQLite shared locks. Durability depends on atomic directory creation, cache coherence and durable writes on the shared filesystem.

Lock acquisition fails after 30 seconds. Never take over a lock based on age. After a crash, verify that the owner PID has exited on the recorded host and that all clients have stopped using the lock. Then move the stale lock directory to `~/.tmp` and let the next write connection recover the SQLite rollback journal.
