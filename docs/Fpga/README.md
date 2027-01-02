# XiangShan Fpga Without DiffTest

[中文](README.zh-CN.md)

This flow supports both `XiangShan-KMHV3` (`kmhv3`) and `XiangShan-KMHV2` (`kmhv2`). `NO_DIFF=1` is supported for XiangShan only.

## Generate RTL

```bash
# KMHV3
make verilog kmhv3 \
  XS_CONFIG=DefaultConfig \
  YAML_CONFIG=$PWD/docs/Fpga/openllc-1M.yml \
  XS_DEBUG_ARGS=--disable-always-basic-diff

# KMHV2
make verilog kmhv2 \
  XS_CONFIG=KunminghuV2Config \
  YAML_CONFIG=$PWD/docs/Fpga/openllc-1M.yml \
  XS_DEBUG_ARGS=--disable-always-basic-diff
```

These options apply [openllc-1M.yml](openllc-1M.yml) (`OpenLLCConfig` on KMHV3 and `L3CacheConfig` on KMHV2) to configure a 1 MiB OpenLLC with one bank, eight ways, and 2048 sets, and disable the always-on basic DiffTest instrumentation. The generated top is `XSTop`, rather than the DiffTest-oriented `SimTop`. `NO_DIFF` is not needed until project generation.

## Package Fpga RTL

Reuse DiffTest's existing `fpga-release` flow after generating `XSTop`:

```bash
make release kmhv3 RELEASE_SUFFIX=nodiff  # or kmhv2
```

The playground target invokes the underlying command below, then extracts the archive and records it as the latest release:

```bash
mkdir -p build/release
NOOP_HOME=$PWD/XiangShan-KMHV3 \
  make -C XiangShan-KMHV3/difftest fpga-release \
    RELEASE_DIR=$PWD/build/release RELEASE_SUFFIX=nodiff
```

`fpga-release` copies `XiangShan-KMHV3/build/` (or `XiangShan-KMHV2/build/` for `kmhv2`) first and applies the existing depth-greater-than-4000 URAM replacement only to the release copy's `build/rtl/array_*.v` files. The generated XiangShan RTL remains unchanged.

## Build A Bitstream

Run Vivado in the current playground worktree:

```bash
make bit kmhv3 NO_DIFF=1 SUFFIX=nodiff  # or kmhv2
```

The Fpga project is named `fpga_vivado_kmh-nodiff` when `SUFFIX=nodiff` is passed (or `fpga_vivado_kmh-nodiff-kmhv3` / `fpga_vivado_kmh-nodiff-kmhv2` with default `SUFFIX`). It consumes `build/rtl` from the latest extracted `fpga-release`, including the release flow's URAM attributes.

## Build A Workload

The following command builds a small AM workload and converts it to the JTAG DDR text format under `ready-to-run/kmhv3-am-hello/`:

```bash
make workload kmhv3 TARGET=am/hello  # or kmhv2
```

## Program And Run

Program on the Fpga host, halt the SoC before writing DDR, then release reset. The XDMA/fpga-host path is intentionally unavailable in this mode.

```bash
make write_bitstream NO_DIFF=1 FPGA_BIT_HOME=/path/to/bitstream
make -C env-scripts/fpga_diff halt_soc \
  FPGA_BIT_HOME=/path/to/bitstream
make write_ddr \
  FPGA_BIT_HOME=/path/to/bitstream \
  WORKLOAD=ready-to-run/kmhv3-am-hello
make reset_cpu FPGA_BIT_HOME=/path/to/bitstream
```
