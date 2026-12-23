# MinJie Playground

MinJie Playground developed by [XiangShan team](https://github.com/OpenXiangShan).

## Documentation

| Flow | Doc Index |
|------|------|
| Checkpoint Scripts | [docs/checkpoint](docs/checkpoint/README.md) |
| Fpga Difftest | [docs/FpgaDiff](docs/FpgaDiff/README.md) |
| Fpga without DiffTest | [English](docs/Fpga/README.md) / [中文](docs/Fpga/README.zh-CN.md) |
| ML Synthesis | [docs/ml-synthesis.md](docs/ml-synthesis.md) |
| Performance Exploration | [scripts/perf-explore](scripts/perf-explore/README.md) / [Skill](skills/perf-explore/SKILL.md) |

## Performance Exploration

Use [`scripts/pex`](scripts/pex) for the shared paper and experiment ledger (Python 3.11+, standard library only). The [perf-explore skill](skills/perf-explore/SKILL.md) describes the research workflow; the CLI, storage, prompt and cases live in [`scripts/perf-explore/`](scripts/perf-explore/).

Pair [perf-analysis](skills/perf-analysis/) for performance diagnosis with [perf-explore](skills/perf-explore/SKILL.md) for mechanism research and experiments.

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
