# perf-explore CLI

Use [`skills/perf-explore/scripts/cli.py`](../scripts/cli.py) to record papers and experiments in the shared ledger. The CLI requires Python 3.11+ and uses only the standard library. The agent makes research decisions using the [exploration workflow](workflow.md) and [perf-analysis](../../perf-analysis/). Use the target project's tools for builds, simulations and performance diagnosis.

The [final report](workflow.md#final-report) must be written in Chinese. Preserve original English performance counter, stat, event and configuration names.

## Ledger access

Before querying or resuming, verify `hostname -s`, the worktree revision and the bound database path. The shared mount has been absent on `open27` and visible on `node030`. Check locally and never use `init` to replace a missing mount.

`query`, `list`, `show` and `stats` use a SQLite read transaction (`mode=ro`) without creating directories or taking the directory lock. If clients lack coherent SQLite byte-range locking, have the owner pause writers and verify a clean DELETE journal before copying. Read the snapshot under `~/.tmp` with both ledger overrides.

## Everyday use

Run the examples from the repository root. From any other directory, invoke the script by absolute path. It loads `store.py` from its own directory without creating a local `__pycache__`. Put the global `--home` and `--db` options before the subcommand. Set `paper_id` to the ID returned by `paper`.

```bash
skills/perf-explore/scripts/cli.py query cache
skills/perf-explore/scripts/cli.py paper --title "Paper title" --path /absolute/path/paper.pdf \
  --subsystem cache --insight "Core mechanism, baseline differences, minimal change and conflicts" --survey-status reviewed
skills/perf-explore/scripts/cli.py start --id cache-study --paper-id "$paper_id" --title "Investigate a cache bottleneck" \
  --goal "Diagnose residual stalls, then test the smallest change. Specify the actual budget." --worktree /absolute/path/worktree
skills/perf-explore/scripts/cli.py iterate --id cache-v1 --run cache-study --variant D2 \
  --hypothesis "Partitioning reduces bank conflicts" --expect "Both replays/KI and CPI fall at representative points"
skills/perf-explore/scripts/cli.py update iteration cache-v1 --data @/absolute/path/result.json
skills/perf-explore/scripts/cli.py list papers --limit 100 --offset 0
skills/perf-explore/scripts/cli.py list iterations --run cache-study
skills/perf-explore/scripts/cli.py show runs cache-study
skills/perf-explore/scripts/cli.py stats
```

The nine subcommands are `init`, `stats`, `paper`, `start`, `iterate`, `update`, `list`, `query` and `show`. Run `skills/perf-explore/scripts/cli.py <command> --help` for details. `init` initializes or checks the schema. Queries open an existing SQLite database in read-only mode.

- `paper --path` copies a local paper to `papers/<sha256>.<ext>`, verifies the content, deduplicates by hash and keeps unique absolute paths in `metadata_json.source_paths`. `source_path` tracks the latest import. Omit `--path` for metadata alone. Link the returned paper ID to a run with `start --paper-id` or `update run --data`.
- `start` records the run immediately and creates `runs/<id>/ai_task.md` with the full [workflow](workflow.md), actual home and database, run ID, goal, bottleneck and worktree. Resume with `show runs <id>` and, if linked, `show papers <id>`. Existing task files stay intact.
- Give each new variant a fresh ID and specify `iterate --parent <iteration-id>`. Runs also support `--parent`. Repeating an update with identical values creates no additional event.

## Records and queries

`update` accepts a JSON object or `@/absolute/path/to/file.json` via `--data`. Use **`provenance` for runs** and **`evidence` for iterations**.

| Table | Writable fields for `update` |
| --- | --- |
| `papers` | `title`, `local_path`, `insight`, `subsystem`, `survey_status`, `metadata` |
| `runs` | `paper_id`, `parent_id`, `title`, `goal`, `bottleneck`, `hypothesis`, `status`, `root_cause`, `lessons`, `worktree`, `artifact_path`, `log_path`, `metrics`, `provenance` |
| `iterations` | `parent_id`, `variant`, `hypothesis`, `expected_observation`, `bottleneck`, `status`, `root_cause`, `lessons`, `worktree`, `artifact_path`, `log_path`, `metrics`, `evidence` |

IDs, iteration membership (`run_id`) and timestamps are fixed or managed by the ledger. `show` returns JSON fields with the `_json` suffix. Read, decode and merge those fields before updating them because each update replaces the entire field. Store the CI run ID or URL and raw artifact locations under the iteration's `evidence.ci_run`. Use `null` for non-CI runs.

Use absolute paths and UTC timestamps. Express gains as decimal fractions and use `null` for unmeasured values. Record the scope, baseline, candidate, seed, region of interest (ROI), sample points and weights.

Valid statuses are `running`, `completed`, `promising`, `rejected` and `blocked`. Apply the [Completion Gate](workflow.md#completion-gate) before closing a run. Foreign keys and lineage checks prevent dangling references, parent iterations from other runs and cycles.

`list` defaults to 100 rows per page. `query` matches a contiguous substring in a current paper, run or iteration field (50 rows per table). A long query with no hits suggests short keywords on stderr and leaves JSON stdout intact. Set `--limit` to 1–1000 and use `--offset` for pagination.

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

New shared directories use mode `2770` to inherit the group. Shared files use `0660`. SQLite uses a DELETE journal and `synchronous=FULL`. Only writers (including `init`) need directory write access for the journal and atomic `<db>.lock/` creation. They record ownership in `owner.json`. Durability depends on atomic directory creation, cache coherence and durable writes on the shared filesystem.

Lock acquisition fails after 30 seconds. Never take over a lock based on age. After a crash, verify that the owner PID has exited on the recorded host and that all clients have stopped using the lock. Then move the stale lock directory to `~/.tmp` and let the next write connection recover the SQLite rollback journal.
