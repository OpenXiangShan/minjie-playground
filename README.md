# MinJie Playground

MinJie Playground developed by [XiangShan team](https://github.com/OpenXiangShan).

## Documentation

| Flow | Doc Index |
|------|------|
| Checkpoint Scripts | [docs/checkpoint](docs/checkpoint/README.md) |
| Fpga Difftest | [docs/FpgaDiff](docs/FpgaDiff/README.md) |
| Fpga without DiffTest | [English](docs/Fpga/README.md) / [Chinese](docs/Fpga/README.zh-CN.md) |
| ML Synthesis | [docs/ml-synthesis.md](docs/ml-synthesis.md) |
| Performance Exploration | [Skill](skills/perf-explore/SKILL.md) / [CLI reference](skills/perf-explore/references/cli.md) |

## Performance Exploration

Use [perf-analysis](skills/perf-analysis/) to diagnose bottlenecks and [perf-explore](skills/perf-explore/SKILL.md) to study mechanisms and run experiments. The skill includes the [exploration workflow](skills/perf-explore/references/workflow.md), [case studies](skills/perf-explore/references/cases.md) and ledger implementation. **The final report must be written in Chinese.**

Run [`skills/perf-explore/scripts/cli.py`](skills/perf-explore/scripts/cli.py) from the repository root or use its absolute path from any other directory. The core ledger requires Python 3.11+ and uses only the standard library. [Feature database and dashboard publication](skills/perf-explore/references/cli.md#feature-publication) is optional.

Before querying, [verify host, ledger mount and worktree visibility](skills/perf-explore/references/cli.md#ledger-access).

```bash
skills/perf-explore/scripts/cli.py --help
skills/perf-explore/scripts/cli.py query cache
skills/perf-explore/scripts/cli.py --home "$HOME/.tmp/perf-explore-isolated" \
  --db "$HOME/.tmp/perf-explore-isolated/exploration.sqlite3" init
```

The shared ledger defaults to `/nfs/home/share/perf-explore/`. The last example sets both `--home` and `--db` to initialize an isolated ledger.

## LICENSE
Copyright © 2020-2026 Institute of Computing Technology, Chinese Academy of Sciences.

Copyright © 2021-2026 Beijing Institute of Open Source Chip

MinJie-playground is licensed under [Mulan PSL v2](LICENSE).
