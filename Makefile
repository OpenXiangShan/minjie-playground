SHELL := /bin/bash

.DEFAULT_GOAL := help

ROOT_DIR := $(abspath .)
BUILD_DIR := $(ROOT_DIR)/build
BUILD_LOG_DIR ?= $(BUILD_DIR)/build-log
LOG_STAMP := $(shell date +%Y%m%d-%H%M%S)
TIME_STAMP := $(shell date +%H%M%S)

DESIGN_GOAL := $(firstword $(filter kmhv3 kmhv2 nutshell boom nut,$(MAKECMDGOALS)))
DESIGN ?= $(DESIGN_GOAL)
ifeq ($(DESIGN),nut)
override DESIGN := nutshell
endif
JOBS ?= 16
NO_DIFF ?= 0

XS_KMHV2_HOME := $(ROOT_DIR)/XiangShan-KMHV2
XS_KMHV3_HOME := $(ROOT_DIR)/XiangShan-KMHV3
NUT_HOME := $(ROOT_DIR)/NutShell
BOOM_HOME ?= $(ROOT_DIR)/riscv-boom
WORKLOAD_HOME := $(ROOT_DIR)/workload-builder
BIN2DDR_HOME := $(ROOT_DIR)/Bin2ddr
DIFFTEST_HOME := $(ROOT_DIR)/difftest
NEMU_HOME := $(ROOT_DIR)/NEMU

DIFFTEST_CONFIG ?= ESBIFDU
DIFFTEST_EXCLUDE ?=

XS_CONFIG ?= FpgaDiffDefaultConfig
XS_DEBUG_ARGS ?= --difftest-config $(DIFFTEST_CONFIG) $(if $(strip $(DIFFTEST_EXCLUDE)),--difftest-exclude $(DIFFTEST_EXCLUDE),)

NUT_BOARD ?= fpgadiff
NUT_MILL_ARGS ?= --difftest-config $(DIFFTEST_CONFIG)
BOOM_CONFIG ?= MediumBoomFpgaConfig

# DESIGN:CPU:DESIGN_HOME
DESIGN_TABLE = \
	kmhv3:kmh:$(XS_KMHV3_HOME) \
	kmhv2:kmh:$(XS_KMHV2_HOME) \
	nutshell:nutshell:$(NUT_HOME) \
	boom:boom:$(BOOM_HOME)
DESIGN_INFO = $(subst :, ,$(or $(filter $(DESIGN):%,$(DESIGN_TABLE)),$(firstword $(DESIGN_TABLE))))
DESIGN_HOME = $(word 3,$(DESIGN_INFO))
FPGA_HOST_HOME ?=
USE_XDMA_H2C ?= 1
FPGA_HOST_ARGS ?= RELEASE=1 FPGA=1 DIFFTEST_PERFCNT=1
RELEASE_DIR ?= $(BUILD_DIR)/release
RELEASE_SUFFIX ?= $(TIME_STAMP)
RELEASE_LOG ?= $(BUILD_LOG_DIR)/release/release-$(DESIGN)-$(LOG_STAMP).log
RELEASE_LATEST_PATH ?= $(RELEASE_DIR)/latest-$(DESIGN).path
RELEASE_LATEST_NAME ?= $(RELEASE_DIR)/latest-$(DESIGN).name
VERILOG_LOG ?= $(BUILD_LOG_DIR)/verilog/verilog-$(DESIGN)-$(LOG_STAMP).log
HOST_LOG ?= $(BUILD_LOG_DIR)/host/host-$(DESIGN)-$(LOG_STAMP).log
WORKLOAD_LOG ?= $(BUILD_LOG_DIR)/workload/workload-$(WORKLOAD_TAG)-$(LOG_STAMP).log

NEMU_PREFIX = $(if $(filter nutshell boom,$(DESIGN)),$(DESIGN),$(if $(filter kmhv2,$(DESIGN)),xs-kmhv2,$(if $(filter kmhv3,$(DESIGN)),xs,)))
NEMU_CONFIG ?= $(if $(NEMU_PREFIX),riscv64-$(NEMU_PREFIX)-$(if $(filter fast fork,$(REF_MODE)),fastref,ref)_defconfig,)
NEMU_SO_NAME ?= riscv64-nemu-interpreter-so
READY_TO_RUN_DIR ?= $(ROOT_DIR)/ready-to-run
NEMU_OUT_DIR ?= $(READY_TO_RUN_DIR)/$(NEMU_CONFIG)
NEMU_OUT_SO ?= $(NEMU_OUT_DIR)/$(NEMU_SO_NAME)
NEMU_SRC_SO ?= $(NEMU_HOME)/build/$(NEMU_SO_NAME)
NEMU_LOG ?= $(BUILD_LOG_DIR)/nemu/nemu-$(NEMU_CONFIG)-$(LOG_STAMP).log

# FPGA_BUILD_REMOTE supports an optional NFS-sharing build host. FPGA_HOST and
# FPGA_RUNTIME support non-NFS run hosts through REMOTE_DIR.
FPGA_BUILD_REMOTE ?=
REMOTE_DIR ?= $(ROOT_DIR)
REMOTE_ENV ?= source ~/.bash_profile &&
SSH ?= ssh
FPGA_HOST ?=
FPGA_COMPUTE_HOST ?= $(FPGA_HOST)
FPGA_RELAY = $(filter-out $(FPGA_COMPUTE_HOST),$(FPGA_HOST))
FPGA_RUNTIME ?= $(FPGA_HOST)

FPGA_DIFF_HOME := $(ROOT_DIR)/env-scripts/fpga_diff

CPU ?= $(word 2,$(DESIGN_INFO))
SUFFIX ?= $(if $(filter kmhv3 kmhv2,$(DESIGN)),$(DESIGN),)
ifeq ($(NO_DIFF),1)
ifeq ($(filter nodiff nodiff-%,$(SUFFIX)),)
override SUFFIX := nodiff$(if $(strip $(SUFFIX)),-$(strip $(SUFFIX)),)
endif
endif
FPGA_BACKEND ?= vivado
DIFFTEST_HOSTIF ?= XDMA
FPGA_KEEP_RUNTIME ?= 0
BIND_UART ?= 1
BIT_SRC_DIR ?= $(shell cat "$(RELEASE_LATEST_PATH)" 2>/dev/null)
CORE_DIR ?= $(BIT_SRC_DIR)/build
RTL_INCLUDE ?=
BIT_ROOT ?= $(ROOT_DIR)/bitstream
BIT_TAG ?= $(DESIGN)-$(LOG_STAMP)
BIT_OUT_DIR ?= $(BIT_ROOT)/$(BIT_TAG)
BIT_LOG ?= $(BUILD_LOG_DIR)/bit/$(FPGA_BACKEND)/bit-$(FPGA_BACKEND)-$(CPU)-$(LOG_STAMP).log
FPGA_BIT_HOME ?=
WORKLOAD ?=

define abs_path
$(if $(strip $(1)),$$(realpath -m "$(1)"))
endef

# $(call remote,<host>,<directory>,<command>[,<ssh-command>])
define remote
$(if $(strip $(1)),env LC_ALL=C $(if $(strip $(4)),$(strip $(4)),$(SSH)) $(strip $(1)) \
	'$(REMOTE_ENV) cd "$(strip $(2))" && $(strip $(3))',$(strip $(3)))
endef

define require_var
	@test -n "$($(1))" || { echo "ERROR: please set $(1)=..."; exit 1; }
endef

define require_design
	@test "$(DESIGN)" = "kmhv3" -o "$(DESIGN)" = "kmhv2" -o "$(DESIGN)" = "nutshell" -o "$(DESIGN)" = "boom" || { \
		echo "ERROR: pass DESIGN=kmhv3/kmhv2/nutshell/boom or make $@ kmhv3/kmhv2/nutshell/boom"; \
		exit 1; \
	}
endef

define link_one_difftest
	dst="$(1)/difftest"; repo="$(1)"; rel=$$(realpath --relative-to="$$repo" "$(DIFFTEST_HOME)"); \
	if [ -L "$$dst" ]; then \
		current=$$(readlink "$$dst"); \
		if [ "$$current" != "$$rel" ]; then unlink "$$dst"; ln -s "$$rel" "$$dst"; fi; \
		echo "$$dst -> $$rel"; \
	elif [ ! -e "$$dst" ]; then \
		ln -s "$$rel" "$$dst"; echo "$$dst -> $$rel"; \
	elif [ -d "$$dst" ] && [ -z "$$(find "$$dst" -mindepth 1 -maxdepth 1 -print -quit)" ]; then \
		rmdir "$$dst"; ln -s "$$rel" "$$dst"; echo "$$dst -> $$rel"; \
	elif [ -d "$$dst" ] && git -C "$$dst" rev-parse --is-inside-work-tree >/dev/null 2>&1; then \
		if [ -n "$$(git -C "$$dst" status --short)" ]; then \
			echo "ERROR: $$dst has local changes; refusing to replace it with top-level difftest"; exit 1; \
		fi; \
		git -C "$$repo" submodule deinit -f difftest; \
		if [ -d "$$dst" ] && [ -z "$$(find "$$dst" -mindepth 1 -maxdepth 1 -print -quit)" ]; then rmdir "$$dst"; fi; \
		test ! -e "$$dst" || { echo "ERROR: $$dst still exists after submodule deinit"; exit 1; }; \
		ln -s "$$rel" "$$dst"; echo "$$dst -> $$rel"; \
	else \
		echo "ERROR: $$dst is not empty and is not a clean git submodule; refusing to replace it"; exit 1; \
	fi
endef

TARGET ?= linux/hello
WORKLOAD_TYPE ?= $(firstword $(subst /, ,$(TARGET)))
WORKLOAD_NAME ?= $(if $(findstring /,$(TARGET)),$(word 2,$(subst /, ,$(TARGET))),$(TARGET))
WORKLOAD_TAG ?= $(DESIGN)-$(subst /,-,$(TARGET))
WORKLOAD_BIN ?=
WORKLOAD_LINUX_BIN := $(WORKLOAD_HOME)/build/linux-workloads/$(WORKLOAD_NAME)/fw_payload.bin
WORKLOAD_AM_BIN_DIR := $(WORKLOAD_HOME)/build/am-workloads/$(WORKLOAD_NAME)/package/bin
WORKLOAD_OUT_DIR ?= $(READY_TO_RUN_DIR)/$(WORKLOAD_TAG)
WORKLOAD_OUT_BIN ?= $(WORKLOAD_OUT_DIR)/$(WORKLOAD_TAG).bin
WORKLOAD_OUT_TXT ?= $(WORKLOAD_OUT_DIR)/$(WORKLOAD_TAG).txt
WORKLOAD_DTB ?= $(if $(filter kmhv2,$(DESIGN)),xiangshan-fpga-AIA-mem16g.dtb,xiangshan-fpga-noAIA-mem16g.dtb)
WORKLOAD_DTB_OFFSET_KB ?= 2048
DTS_ISA_CONFIG ?= $(if $(filter kmhv2,$(DESIGN)),kunminghu-v2,$(if $(filter kmhv3,$(DESIGN)),kunminghu-v3,))
BIN2DDR_ARGS ?=

# AM workload: select ARCH and CPPFLAGS based on DESIGN
AM_ARCH ?= $(if $(filter nutshell,$(DESIGN)),riscv64-nutshell,riscv64-xs)
AM_CPPFLAGS  ?= -DUART16550=1

HOST ?=
DIFF ?=
RAM_SIZE ?= $(if $(filter nutshell boom,$(DESIGN)),2GB,16GB)
RANDOM_MEM ?= 1
SEED ?= 1234
AXI_DELAY ?= 0
RUN_LOG ?= $(BUILD_DIR)/run-log/run-$$(date +%Y%m%d-%H%M%S).log

.PHONY: help init link_difftest clean verilog release host project bit \
	write_bitstream write_flash write_ddr reset_cpu workload nemu run_host ila_clear \
	kmhv3 kmhv2 nutshell boom nut

help:
	@printf '%s\n' 'FpgaDiff playground targets:'
	@printf '%s\n' '  make init                         init top submodules; run submodule init where available'
	@printf '%s\n' '  make verilog kmhv3                build XiangShan KMHV3 FPGA DiffTest Verilog'
	@printf '%s\n' '  make verilog kmhv2                build XiangShan KMHV2 FPGA DiffTest Verilog'
	@printf '%s\n' '  make verilog nutshell             build NutShell FPGA DiffTest Verilog'
	@printf '%s\n' '  make verilog boom                 build MediumBoomFpgaConfig'
	@printf '%s\n' '  make release kmhv3                package RTL/difftest release (or kmhv2/nutshell/boom)'
	@printf '%s\n' '  make host kmhv3 FPGA_HOST_HOME=...'
	@printf '%s\n' '  make project kmhv3                prepare a vivado (default) or uvhs project'
	@printf '%s\n' '  make bit kmhv3                    build with FPGA_BACKEND=vivado (default) or uvhs'
	@printf '%s\n' '  make workload kmhv3 TARGET=am/hello     build workload and generate ready-to-run/<design>-<target>'
	@printf '%s\n' '  make workload kmhv3 TARGET=linux/hello  # kmhv3 defaults to xiangshan-fpga-noAIA-mem16g.dtb; kmhv2 to xiangshan-fpga-AIA-mem16g.dtb'
	@printf '%s\n' '  make nemu kmhv3                   build NEMU ref so into ready-to-run/<NEMU_CONFIG>/ (or kmhv2/nutshell/boom)'
	@printf '%s\n' '  make write_bitstream FPGA_BIT_HOME=...'
	@printf '%s\n' '  make write_flash WORKLOAD=<boot-image> FPGA_BIT_HOME=...'
	@printf '%s\n' '  make write_ddr WORKLOAD=<workload-dir-or-txt> FPGA_BIT_HOME=...'
	@printf '%s\n' '  make reset_cpu FPGA_BIT_HOME=...'
	@printf '%s\n' '  make run_host FPGA_BIT_HOME=... WORKLOAD=<workload-dir> [HOST=...] [DIFF=/path/to/nemu-so]'
	@printf '%s\n' ''
	@printf '%s\n' 'run_host auto-finds fpga-host under FPGA_BIT_HOME and .bin/.txt under WORKLOAD.'
	@printf '%s\n' 'Set WORKLOAD_DTB=<dtb-name> to override the default Linux DTB splice before Bin2ddr.'
	@printf '%s\n' 'DTS_ISA_CONFIG defaults to kunminghu-v3 for kmhv3 and kunminghu-v2 for kmhv2.'
	@printf '%s\n' 'Vector DiffTest is enabled by default; set DIFFTEST_EXCLUDE=Vec for a no-vector build.'
	@printf '%s\n' 'Set DIFF=/path/to/nemu-so for diff mode; leave DIFF empty for --no-diff.'
	@printf '%s\n' 'Set FPGA_BACKEND=uvhs to use the UVHS compile, runtime, memory, reset, and ILA paths.'
	@printf '%s\n' 'Set DIFFTEST_HOSTIF=GBUS with FPGA_BACKEND=uvhs to use UVHS GBus instead of XDMA.'
	@printf '%s\n' 'Set FPGA_HOST, optionally FPGA_COMPUTE_HOST and FPGA_RUNTIME.'
	@printf '%s\n' 'Use FPGA_KEEP_RUNTIME=1 for consecutive runs.'
	@printf '%s\n' ''
	@printf '%s\n' 'Set FPGA_BUILD_REMOTE for an NFS build host; set REMOTE_DIR for FPGA hosts.'

# Keep design difftest as symlinks to the top-level difftest; otherwise
# their submodule init checks out the shared difftest to their gitlink commits.
init:
	git submodule update --init
	git -C $(XS_KMHV2_HOME) config submodule.difftest.update none
	git -C $(XS_KMHV3_HOME) config submodule.difftest.update none
	git -C $(NUT_HOME) config submodule.difftest.update none
	git -C $(BOOM_HOME) config submodule.difftest.update none
	$(MAKE) -C $(XS_KMHV2_HOME) init
	$(MAKE) -C $(XS_KMHV3_HOME) init
	$(MAKE) -C $(BOOM_HOME) init
	$(MAKE) -C $(WORKLOAD_HOME) init
	$(MAKE) -C $(BIN2DDR_HOME) FPGA=1
	$(MAKE) link_difftest

link_difftest:
	@set -e; \
	test -d "$(DIFFTEST_HOME)" || { echo "ERROR: missing top-level difftest at $(DIFFTEST_HOME)"; exit 1; }; \
	$(foreach entry,$(DESIGN_TABLE),$(call link_one_difftest,$(word 3,$(subst :, ,$(entry))));)

clean:
	$(call require_design)
	$(MAKE) -C $(DESIGN_HOME) clean

verilog:
	$(call require_design)
	$(MAKE) link_difftest
	mkdir -p $(dir $(VERILOG_LOG))
ifeq ($(DESIGN),nutshell)
	set -o pipefail; \
	NOOP_HOME=$(NUT_HOME) \
	$(MAKE) -C $(NUT_HOME) verilog BOARD=$(NUT_BOARD) \
		MILL_ARGS="$(NUT_MILL_ARGS)" -j$(JOBS) 2>&1 | tee $(VERILOG_LOG)
else ifeq ($(DESIGN),boom)
	set -o pipefail; \
	NOOP_HOME=$(BOOM_HOME) \
	$(MAKE) -C $(BOOM_HOME) verilog CONFIG=$(BOOM_CONFIG) \
		DIFFTEST_CONFIG=$(DIFFTEST_CONFIG) \
		-j$(JOBS) 2>&1 | tee $(VERILOG_LOG)
else
	set -o pipefail; \
	NOOP_HOME=$(DESIGN_HOME) \
	$(MAKE) -C $(DESIGN_HOME) verilog FPGA=1 CONFIG=$(XS_CONFIG) \
		DEBUG_ARGS="$(XS_DEBUG_ARGS)" -j$(JOBS) 2>&1 | tee $(VERILOG_LOG)
endif

release:
	$(call require_design)
	$(MAKE) link_difftest
	mkdir -p "$(RELEASE_DIR)" $(dir $(RELEASE_LOG))
	set -o pipefail; \
	NOOP_HOME=$(DESIGN_HOME) \
	$(MAKE) -C $(DESIGN_HOME)/difftest \
		fpga-release RELEASE_DIR=$(RELEASE_DIR) RELEASE_SUFFIX=$(RELEASE_SUFFIX) 2>&1 | tee $(RELEASE_LOG); \
	release_home=$$(sed -n 's/^Release FpgaDiff to \(.*\) done\.$$/\1/p' $(RELEASE_LOG) | tail -n 1); \
	test -n "$$release_home" || { echo "ERROR: failed to parse release path from $(RELEASE_LOG)"; exit 1; }; \
	release_name=$$(basename "$$release_home"); \
	release_pkg="$(RELEASE_DIR)/$$release_name.tar.gz"; \
	test -f "$$release_pkg" || { echo "ERROR: release package not found: $$release_pkg"; exit 1; }; \
	rm -rf "$(RELEASE_DIR)/$$release_name"; \
	tar -xzf "$$release_pkg" -C "$(RELEASE_DIR)"; \
	printf '%s\n' "$(RELEASE_DIR)/$$release_name" > "$(RELEASE_LATEST_PATH)"; \
	printf '%s\n' "$$release_name" > "$(RELEASE_LATEST_NAME)"; \
	echo "Release extracted to $(RELEASE_DIR)/$$release_name"; \
	echo "Release name written to $(RELEASE_LATEST_NAME)"

host:
	$(call require_design)
	$(call require_var,FPGA_HOST_HOME)
	mkdir -p $(dir $(HOST_LOG))
	set -o pipefail; \
	NOOP_HOME=$(FPGA_HOST_HOME) \
		$(MAKE) -C $(FPGA_HOST_HOME)/difftest fpga-host $(FPGA_HOST_ARGS) \
			USE_XDMA_H2C=$(USE_XDMA_H2C) \
			2>&1 | tee $(HOST_LOG)
	@test -x "$(FPGA_HOST_HOME)/build/fpga-host"
	@echo "FPGA_HOST_HOME=$(abspath $(FPGA_HOST_HOME))"
	@echo "FPGA_HOST_BINARY=$(abspath $(FPGA_HOST_HOME))/build/fpga-host"

project:
	$(call remote,$(FPGA_BUILD_REMOTE),$(ROOT_DIR),\
		$(MAKE) -C $(FPGA_DIFF_HOME) project \
		FPGA_BACKEND=$(FPGA_BACKEND) DIFFTEST_HOSTIF=$(DIFFTEST_HOSTIF) CPU=$(CPU) SUFFIX="$(SUFFIX)" \
		CORE_DIR=$(CORE_DIR) RTL_INCLUDE="$(RTL_INCLUDE)" NO_DIFF=$(NO_DIFF))

bit:
	$(call require_design)
	$(call remote,$(FPGA_BUILD_REMOTE),$(ROOT_DIR),\
		set -e; \
		release_src="$(BIT_SRC_DIR)"; \
		test -n "$$release_src" || { \
			echo "ERROR: missing latest release path: $(RELEASE_LATEST_PATH)"; \
			echo "Run make release $(DESIGN) first or set BIT_SRC_DIR=..."; \
			exit 1; \
		}; \
		test -d "$$release_src" || { \
			echo "ERROR: bit release directory not found: $$release_src"; \
			exit 1; \
		}; \
		test -n "$(BIT_OUT_DIR)" && test "$(BIT_OUT_DIR)" != "/" || { \
			echo "ERROR: refusing unsafe BIT_OUT_DIR=$(BIT_OUT_DIR)"; \
			exit 1; \
		}; \
		rm -rf "$(BIT_OUT_DIR)"; \
		mkdir -p $(dir $(BIT_LOG)) "$(BIT_OUT_DIR)")
	$(call remote,$(FPGA_BUILD_REMOTE),$(ROOT_DIR),\
		set -o pipefail; \
		$(MAKE) -C $(FPGA_DIFF_HOME) bitstream FPGA_BACKEND=$(FPGA_BACKEND) DIFFTEST_HOSTIF=$(DIFFTEST_HOSTIF) \
			CPU=$(CPU) SUFFIX="$(SUFFIX)" CORE_DIR=$(CORE_DIR) \
			RTL_INCLUDE="$(RTL_INCLUDE)" NO_DIFF=$(NO_DIFF) \
			2>&1 | tee $(BIT_LOG))
	$(call remote,$(FPGA_BUILD_REMOTE),$(ROOT_DIR),\
		set -o pipefail; \
		release_src="$(BIT_SRC_DIR)"; \
		$(MAKE) -C $(FPGA_DIFF_HOME) stage_bitstream FPGA_BACKEND=$(FPGA_BACKEND) DIFFTEST_HOSTIF=$(DIFFTEST_HOSTIF) \
			CPU=$(CPU) SUFFIX="$(SUFFIX)" NO_DIFF=$(NO_DIFF) \
			FPGA_BIT_ARTIFACT_DIR=$(BIT_OUT_DIR) && \
		cp -a "$$release_src" "$(BIT_OUT_DIR)/" && \
		find "$(BIT_OUT_DIR)" -maxdepth 1 -mindepth 1 | sort | tee -a $(BIT_LOG) && \
		echo "FPGA_BIT_HOME=$(BIT_OUT_DIR)")

write_bitstream:
ifeq ($(DIFFTEST_HOSTIF),XDMA)
ifneq ($(strip $(FPGA_RUNTIME)),$(strip $(FPGA_HOST)))
	$(call remote,$(FPGA_HOST),$(REMOTE_DIR),\
		$(MAKE) -C env-scripts/fpga_diff pcie_remove)
endif
endif
	$(call remote,$(FPGA_RUNTIME),$(REMOTE_DIR),\
		$(MAKE) -C env-scripts/fpga_diff write_bitstream \
		FPGA_BACKEND=$(FPGA_BACKEND) DIFFTEST_HOSTIF=$(DIFFTEST_HOSTIF) CPU=$(CPU) SUFFIX="$(SUFFIX)" \
		NO_DIFF=$(NO_DIFF) FPGA_BIT_HOME="$(call abs_path,$(FPGA_BIT_HOME))")
ifeq ($(DIFFTEST_HOSTIF),XDMA)
ifneq ($(strip $(FPGA_RUNTIME)),$(strip $(FPGA_HOST)))
	$(call remote,$(FPGA_HOST),$(REMOTE_DIR),\
		$(MAKE) -C env-scripts/fpga_diff pcie_rescan)
endif
endif

write_flash:
	$(call require_var,WORKLOAD)
	$(call remote,$(FPGA_RUNTIME),$(REMOTE_DIR),\
		bootrom=$(call abs_path,$(WORKLOAD)); \
		$(MAKE) -C env-scripts/fpga_diff write_flash FPGA_BACKEND=$(FPGA_BACKEND) DIFFTEST_HOSTIF=$(DIFFTEST_HOSTIF) \
		CPU=$(CPU) SUFFIX="$(SUFFIX)" NO_DIFF=$(NO_DIFF) \
		FPGA_BIT_HOME="$(call abs_path,$(FPGA_BIT_HOME))" WORKLOAD="$$bootrom")

write_ddr:
	$(call require_var,WORKLOAD)
	$(call remote,$(FPGA_RUNTIME),$(REMOTE_DIR),\
		workload=$(call abs_path,$(WORKLOAD)); \
		test -d "$$workload" && workload=$$(echo "$$workload"/*.txt) || true; \
		$(MAKE) -C env-scripts/fpga_diff write_ddr FPGA_BACKEND=$(FPGA_BACKEND) DIFFTEST_HOSTIF=$(DIFFTEST_HOSTIF) \
		CPU=$(CPU) SUFFIX="$(SUFFIX)" NO_DIFF=$(NO_DIFF) \
		FPGA_BIT_HOME="$(call abs_path,$(FPGA_BIT_HOME))" WORKLOAD="$$workload")

reset_cpu:
	$(call remote,$(FPGA_RUNTIME),$(REMOTE_DIR),\
		$(MAKE) -C env-scripts/fpga_diff reset_cpu \
		FPGA_BACKEND=$(FPGA_BACKEND) DIFFTEST_HOSTIF=$(DIFFTEST_HOSTIF) CPU=$(CPU) SUFFIX="$(SUFFIX)" \
		NO_DIFF=$(NO_DIFF) FPGA_BIT_HOME="$(call abs_path,$(FPGA_BIT_HOME))")

ila_clear:
	$(call remote,$(FPGA_RUNTIME),$(REMOTE_DIR),\
		$(MAKE) -C env-scripts/fpga_diff $@ \
		FPGA_BACKEND=$(FPGA_BACKEND) DIFFTEST_HOSTIF=$(DIFFTEST_HOSTIF) CPU=$(CPU) SUFFIX="$(SUFFIX)" \
		NO_DIFF=$(NO_DIFF) FPGA_BIT_HOME="$(call abs_path,$(FPGA_BIT_HOME))")

workload:
	$(call require_design)
	mkdir -p "$(WORKLOAD_OUT_DIR)" $(dir $(WORKLOAD_LOG))
	set -o pipefail; \
	if [ "$(WORKLOAD_TYPE)" = "am" ]; then \
		$(MAKE) -C $(WORKLOAD_HOME) $(TARGET) ARCH=$(AM_ARCH) CPPFLAGS="$(AM_CPPFLAGS)" -j$(JOBS) 2>&1 | tee $(WORKLOAD_LOG); \
	else \
		$(MAKE) -C $(WORKLOAD_HOME) $(TARGET) DEFAULT_DTB=$(basename $(WORKLOAD_DTB)) $(if $(strip $(DTS_ISA_CONFIG)),DTS_ISA_CONFIG=$(DTS_ISA_CONFIG),) -j$(JOBS) 2>&1 | tee $(WORKLOAD_LOG); \
	fi
	set -o pipefail; src="$(WORKLOAD_BIN)"; \
	if [ -z "$$src" ] && [ "$(WORKLOAD_TYPE)" = "linux" ]; then src="$(WORKLOAD_LINUX_BIN)"; fi; \
	if [ -z "$$src" ] && [ "$(WORKLOAD_TYPE)" = "am" ]; then \
		src=$$(find "$(WORKLOAD_AM_BIN_DIR)" -maxdepth 1 -type f -name '*.bin' | sort | head -n 1); \
	fi; \
	test -n "$$src" && test -f "$$src" || { echo "ERROR: workload binary not found. Set WORKLOAD_BIN=..."; exit 1; }; \
	cp "$$src" $(WORKLOAD_OUT_BIN) 2>&1 | tee -a $(WORKLOAD_LOG)
	set -o pipefail; \
	if [ "$(WORKLOAD_TYPE)" = "linux" ]; then \
		dtb="$(WORKLOAD_HOME)/build/linux-workloads/$(WORKLOAD_NAME)/dt/$(WORKLOAD_DTB)"; \
		test -f "$$dtb" || { echo "ERROR: workload dtb not found: $$dtb"; exit 1; }; \
		dd conv=notrunc bs=1024 seek=$(WORKLOAD_DTB_OFFSET_KB) if="$$dtb" of="$(WORKLOAD_OUT_BIN)" \
			2>&1 | tee -a $(WORKLOAD_LOG); \
	fi
	set -o pipefail; $(MAKE) -C $(BIN2DDR_HOME) FPGA=1 2>&1 | tee -a $(WORKLOAD_LOG)
	set -o pipefail; \
	$(BIN2DDR_HOME)/bin2ddr -i $(WORKLOAD_OUT_BIN) -o $(WORKLOAD_OUT_TXT) \
		$(BIN2DDR_ARGS) 2>&1 | tee -a $(WORKLOAD_LOG)

nemu:
	@test -n "$(NEMU_CONFIG)" || { echo "ERROR: pass NEMU_CONFIG=... or make nemu kmhv3/kmhv2/nutshell/boom"; exit 1; }
	mkdir -p "$(NEMU_OUT_DIR)" $(dir $(NEMU_LOG))
	set -o pipefail; $(MAKE) -C $(NEMU_HOME) NEMU_HOME=$(NEMU_HOME) $(NEMU_CONFIG) 2>&1 | tee $(NEMU_LOG)
	set -o pipefail; $(MAKE) -C $(NEMU_HOME) NEMU_HOME=$(NEMU_HOME) -j$(JOBS) 2>&1 | tee -a $(NEMU_LOG)
	test -f "$(NEMU_SRC_SO)" || { echo "ERROR: NEMU ref so not found: $(NEMU_SRC_SO)"; exit 1; }
	cp -f "$(NEMU_SRC_SO)" "$(NEMU_OUT_SO)" 2>&1 | tee -a $(NEMU_LOG)
	echo "NEMU ref so copied to $(NEMU_OUT_SO)" | tee -a $(NEMU_LOG)

RUN_HOST_ARGS ?=
override RUN_HOST_ARGS += -i "$$workload_bin"
override RUN_HOST_ARGS += $(if $(strip $(DIFF)),--diff $(call abs_path,$(DIFF)),--no-diff)
override RUN_HOST_ARGS += $(if $(strip $(RAM_SIZE)),--ram-size=$(RAM_SIZE),)
override RUN_HOST_ARGS += $(if $(filter 1,$(RANDOM_MEM)),--random-mem --seed=$(SEED),)
override RUN_HOST_ARGS += --cpu-axi-delay=$(AXI_DELAY)

# host_env creates the run-scoped UART bridge by default. Its cleanup command
# releases the bridge when the fpga-host shell exits.
run_host:
	$(call require_var,FPGA_BIT_HOME)
	$(call require_var,WORKLOAD)
	@run_log="$(RUN_LOG)"; mkdir -p "$$(dirname "$$run_log")"; \
	exec > >(setsid tee "$$run_log") 2>&1; \
	host_status=0; runtime_status=0; \
	$(call remote,$(FPGA_COMPUTE_HOST),$(REMOTE_DIR),\
		fpga_bit_home=$(call abs_path,$(FPGA_BIT_HOME)); \
		workload_home=$(call abs_path,$(WORKLOAD)); \
		workload_bin=$$(find "$$workload_home" -maxdepth 1 -type f -name "*.bin" -print -quit); \
		workload_txt=$$(find "$$workload_home" -maxdepth 1 -type f -name "*.txt" -print -quit); \
		host=$(if $(strip $(HOST)),$(call abs_path,$(HOST)),); \
		test -n "$$host" || host=$$(find "$$fpga_bit_home" -type f -path "*/build/fpga-host" -print -quit); \
		host_env=$$($(MAKE) -s -C env-scripts/fpga_diff \
			$(if $(FPGA_RELAY),relay_host_env,host_env) \
			FPGA_BACKEND=$(FPGA_BACKEND) DIFFTEST_HOSTIF=$(DIFFTEST_HOSTIF) CPU=$(CPU) SUFFIX="$(SUFFIX)" \
			NO_DIFF=$(NO_DIFF) BIND_UART=$(BIND_UART) REMOTE_ENV="$(REMOTE_ENV)" \
			FPGA_RUNTIME="$(if $(filter $(FPGA_COMPUTE_HOST),$(FPGA_RUNTIME)),,$(FPGA_RUNTIME))" \
			$(if $(FPGA_RELAY),FPGA_RELAY_BOARD="$(FPGA_HOST)") \
			WORKLOAD="$$workload_txt") || exit $$?; \
		eval "$$host_env"; \
		trap "$${FPGA_HOST_CLEANUP_CMD:-:}" 0; \
		trap "exit 130" INT; trap "exit 143" TERM; \
		"$$host" $(RUN_HOST_ARGS)) || host_status=$$?; \
	if [ "$(FPGA_KEEP_RUNTIME)" != 1 ]; then \
		$(call remote,$(FPGA_RUNTIME),$(REMOTE_DIR),\
			$(MAKE) -C env-scripts/fpga_diff runtime_stop \
			FPGA_BACKEND=$(FPGA_BACKEND) DIFFTEST_HOSTIF=$(DIFFTEST_HOSTIF) CPU=$(CPU) SUFFIX="$(SUFFIX)" \
			NO_DIFF=$(NO_DIFF)) || runtime_status=$$?; \
	fi; \
	((host_status == 0)) || exit $$host_status; \
	exit $$runtime_status

kmhv3 kmhv2 nutshell boom nut:
	@:
