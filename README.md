# MinJie Playground

MinJie Playground developed by [XiangShan team](https://github.com/OpenXiangShan).

## Documentation

| Flow | Doc Index |
|------|------|
| Checkpoint Scripts | [docs/checkpoint](docs/checkpoint/README.md) |
| Fpga Difftest | [docs/FpgaDiff](docs/FpgaDiff/README.md) |
| Fpga without DiffTest | [English](docs/Fpga/README.md) / [中文](docs/Fpga/README.zh-CN.md) |
| ML Synthesis | [docs/ml-synthesis.md](docs/ml-synthesis.md) |
| Performance Exploration | [Skill](skills/perf-explore/SKILL.md) / [CLI reference](skills/perf-explore/references/cli.md) |

## Performance Exploration

Use [perf-analysis](skills/perf-analysis/) to diagnose bottlenecks and [perf-explore](skills/perf-explore/SKILL.md) to study mechanisms and run experiments. The skill includes the [exploration workflow](skills/perf-explore/references/workflow.md), [case studies](skills/perf-explore/references/cases.md) and ledger implementation. **The final report must be written in Chinese.**

Use [`scripts/pex`](scripts/pex) to query and update the shared paper and experiment ledger. It requires Python 3.11+ and uses only the standard library.

```bash
./scripts/pex --help
./scripts/pex query "cache bottleneck"
./scripts/pex --home "$HOME/.tmp/perf-explore-isolated" --db "$HOME/.tmp/perf-explore-isolated/exploration.sqlite3" init
```

The default ledger is `/nfs/home/share/perf-explore/`. Use explicit `--home` and `--db` paths for isolated experiments. Invoke `scripts/pex` by absolute path from any working directory.

## LICENSE
Copyright © 2020-2026 Institute of Computing Technology, Chinese Academy of Sciences.

Copyright © 2021-2026 Beijing Institute of Open Source Chip

MinJie-playground is licensed under [Mulan PSL v2](LICENSE).
