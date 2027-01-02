# Project Layout

## Repository Overview

```text
minjie-playground/
├── Makefile                 # Top-level build orchestrator
├── AGENTS.md                # Agent guidelines (points here)
├── docs/                    # Project documentation
├── difftest/                # DiffTest framework (shared by XS, NutShell & BOOM)
├── XiangShan-KMHV2/         # XiangShan Kunminghu V2 RTL (kunminghu-v2)
├── XiangShan-KMHV3/         # XiangShan Kunminghu V3 RTL (kunminghu-v3)
├── NutShell/                # NutShell RTL source
├── riscv-boom/              # BOOM RTL source (dev-difftest)
├── NEMU/                    # NEMU reference model
├── workload-builder/        # Workload compilation (Linux & AM)
├── Bin2ddr/                 # Binary-to-DDR-txt converter
├── env-scripts/             # FPGA environment scripts & Vivado projects
│   └── fpga_diff/           # Vivado project, TCL scripts, constraints
├── build/                   # Build outputs (gitignored)
│   ├── build-log/           # Logs grouped by build stage and FPGA backend
│   ├── release/             # Release tarballs and unpacked directories
│   └── run-log/             # fpga-host runtime logs
├── ready-to-run/            # NEMU SO and workload binaries (gitignored)
├── bitstream/               # Bitstream bundles with release (gitignored)
└── jobs/                    # Debug job directories (gitignored)
```

## Component Roles

| Component | Role |
|-----------|------|
| `difftest/` | DiffTest hardware modules + software checkers + FPGA host binary. Linked into XiangShan-KMHV2, XiangShan-KMHV3, NutShell, and BOOM via `make init`. |
| `XiangShan-KMHV2/` | XiangShan Kunminghu V2 RTL (`kunminghu-v2`). Generates Verilog for FPGA synthesis (`DESIGN=kmhv2`). |
| `XiangShan-KMHV3/` | XiangShan Kunminghu V3 RTL (`kunminghu-v3`). Generates Verilog for FPGA synthesis (`DESIGN=kmhv3`). |
| `NutShell/` | NutShell RTL. Generates Verilog for FPGA synthesis. |
| `riscv-boom/` | BOOM RTL. Generates FPGA Verilog with external MMIO AXI. |
| `NEMU/` | RISC-V emulator used as the DiffTest reference model. Compiled into a `.so` shared library. |
| `workload-builder/` | Builds Linux and AM (bare-metal) workloads with device trees, OpenSBI, and rootfs. |
| `Bin2ddr/` | Converts a binary image into a `.txt` file for JTAG DDR initialization. H2C runs use the workload `.bin` directly. |
| `env-scripts/fpga_diff/` | Vivado/UVHS project files, Tcl scripts for synthesis/bitstream, and FPGA operation tools (write bitstream, halt SoC, write DDR, write flash, reset CPU). |

## Output Directories

| Path | Contents |
|------|----------|
| `build/release/` | Release tarballs, unpacked releases, `latest-<design>.path` and `latest-<design>.name` |
| `build/build-log/<stage>/` | Logs grouped by stage; bit logs add a `<backend>` subdirectory |
| `build/run-log/` | `run_host` runtime logs with timestamps |
| `ready-to-run/<nemu-config>/` | NEMU reference SO (`riscv64-nemu-interpreter-so`) |
| `ready-to-run/<design>-<target>/` | Workload `.bin` for H2C loading, plus Bin2ddr `.txt` for JTAG DDR loading |
| `bitstream/<design>-<time>/` | Bitstream bundle: `.bit`, `.ltx`, and the release directory used for synthesis |
| `jobs/<job-id>/` | Debug job artifacts: plan, progress, commands, logs (see [debug-flow.md](./debug-flow.md)) |

## Key Files

| File | Purpose |
|------|---------|
| `Makefile` | Top-level build targets (`init`, `verilog`, `release`, `host`, `project`, `bit`, `nemu`, `workload`, `write_bitstream`, `write_flash`, `write_ddr`, `reset_cpu`, `run_host`) |
| `build/release/latest-<design>.path` | Absolute path to the most recent release (for local use) |
| `build/release/latest-<design>.name` | Release directory name only (for constructing remote paths) |
| `env-scripts/fpga_diff/Makefile` | Vivado/UVHS project, build, programming, memory, and runtime targets |
| `workload-builder/dts/` | Build-time device tree generator and platform profiles |
| `difftest/docs/` | DiffTest internal documentation (hardware pipeline, software checkers, config letters) |
