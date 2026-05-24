#!/usr/bin/env python3
"""
Spec-driven build and simulation script for RTL_SUBSYSTEM_INTEGRATE.

Reads the subsystem specification YAML to auto-discover RTL files,
then compiles and simulates with the selected backend.

Usage:
    # Compile + simulate (default iverilog)
    python scripts/build_sim.py all

    # Compile only
    python scripts/build_sim.py compile

    # Simulate only (after compile)
    python scripts/build_sim.py sim

    # List RTL files
    python scripts/build_sim.py rtl

    # With specific spec and simulator
    python scripts/build_sim.py --spec schemas/subsystem/subsystem_spec_example.yml compile
    python scripts/build_sim.py --simulator questa all
"""

import subprocess
import sys
import os
from pathlib import Path
from abc import ABC, abstractmethod
from typing import List, Optional

try:
    import yaml
except ImportError:
    yaml = None


# ============================================================================
# Project root
# ============================================================================
ROOT = Path(__file__).parent.parent
DEFAULT_SPEC = ROOT / "schemas" / "subsystem" / "subsystem_spec_example.yml"
BUILD_DIR = ROOT / "build"


# ============================================================================
# Spec-driven RTL file discovery
# ============================================================================
def topological_sort_ips(ips: list) -> list:
    """Topological sort of IPs based on reset_order or dependencies.
    This is a simple stable sort since most RTL DAGs are flat at IP level."""
    if not ips:
        return ips
    # If there's a reset_order in the spec, use it
    # Otherwise preserve original order (which is usually correct)
    return list(ips)


def get_rtl_files_from_spec(spec_path: Optional[str] = None) -> List[str]:
    """Discover RTL files from spec YAML, with fallback to legacy hardcoded list."""
    if spec_path and yaml:
        spec_path_obj = Path(spec_path)
        if spec_path_obj.exists():
            with open(spec_path_obj) as f:
                spec = yaml.safe_load(f)
            if spec:
                return _resolve_from_spec(spec)

    # Fallback: use hardcoded list (legacy)
    return _legacy_rtl_files()


def _resolve_from_spec(spec: dict) -> List[str]:
    """Resolve RTL file list from spec structure."""
    rtl_base = ROOT / "rtl"
    files = []

    # 1. Infrastructure: clock & reset, bus, decoder, IRQ controller
    infra = spec.get("subsystem", {}).get("infrastructure", [])
    if not infra:
        # Derive from known patterns
        infra_modules = [
            ("clk", "clk_rst_gen"),
            ("bus", "apb_crossbar"),
            ("irq", "irq_controller"),
        ]
    else:
        infra_modules = [(i.get("dir", ""), i.get("module", "")) for i in infra]

    for dir_name, module_name in infra_modules:
        fp = rtl_base / dir_name / f"{module_name}.sv"
        if fp.exists():
            files.append(str(fp))

    # 2. IPs from bus slaves
    bus_info = spec.get("bus", {})
    slaves = bus_info.get("slaves", [])

    # Build a lookup for IP module -> file path
    # First try ips/ directory
    known_ips = {
        "i2c_controller": "ips/i2c_controller/i2c_controller.sv",
        "ot_dma_core": "ips/ot_dma/ot_dma_core.sv",
        "gpio_ctrl": "ips/gpio_ctrl.sv",
    }

    for slave in slaves:
        ip_mod = slave.get("ip_module", "")
        ip_spec_rel = slave.get("ip_spec", "")

        if ip_mod in known_ips:
            fp = rtl_base / known_ips[ip_mod]
        elif ip_spec_rel:
            # Try to find from ip_spec path
            ip_spec_path = ROOT / ip_spec_rel
            # Assume module.sv lives next to the spec
            fp = ip_spec_path.parent / f"{ip_mod}.sv"
        else:
            # Try by name in ips/
            fp = rtl_base / "ips" / ip_mod / f"{ip_mod}.sv"
            if not fp.exists():
                fp = rtl_base / "ips" / f"{ip_mod}.sv"

        if fp.exists():
            files.append(str(fp))

    # 3. Integration top
    top_file = rtl_base / "integration" / "subsystem_top.sv"
    if top_file.exists():
        files.append(str(top_file))

    return files


def _legacy_rtl_files() -> List[str]:
    """Fallback: hardcoded RTL file list (original behavior)."""
    base = ROOT / "rtl"
    files = [
        base / "clk" / "clk_rst_gen.sv",
        base / "bus" / "apb_crossbar.sv",
        base / "irq" / "irq_controller.sv",
        base / "ips" / "ot_dma" / "ot_dma_core.sv",
        base / "ips" / "i2c_controller" / "i2c_controller.sv",
        base / "ips" / "gpio_ctrl.sv",
        base / "integration" / "subsystem_top.sv",
    ]
    return [str(f) for f in files if f.exists()]


# ============================================================================
# Simulator backends
# ============================================================================
class SimulatorBackend(ABC):
    """Abstract base for simulator backends."""

    @abstractmethod
    def name(self) -> str:
        ...

    @abstractmethod
    def compile(self, files: List[str], output: str) -> bool:
        ...

    @abstractmethod
    def run(self, binary: str, vcd: str) -> bool:
        ...


class IVerilogBackend(SimulatorBackend):
    """Icarus Verilog (iverilog) backend."""

    def name(self) -> str:
        return "iverilog"

    def compile(self, files: List[str], output: str) -> bool:
        all_files = files + [self._tb_file()]
        self._print_file_list(all_files)

        Path(output).parent.mkdir(parents=True, exist_ok=True)
        cmd = ["iverilog", "-o", output, "-g2005-sv"] + all_files
        print(f"\nCommand: {' '.join(cmd)}\n")

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            print("COMPILE FAILED:")
            print(result.stderr)
            return False
        print("COMPILE SUCCESS")
        return True

    def run(self, binary: str, vcd: str) -> bool:
        cmd = ["vvp", binary, f"+vcd_file={vcd}"]
        print(f"\nRunning: {' '.join(cmd)}\n")

        result = subprocess.run(cmd, capture_output=True, text=True)
        print(result.stdout)
        if result.stderr:
            print("STDERR:", result.stderr)
        return result.returncode == 0

    def _tb_file(self) -> str:
        return str(ROOT / "tb" / "subsystem" / "tb_subsystem.sv")

    def _print_file_list(self, files: List[str]):
        print("RTL files:")
        for f in files:
            print(f"  {f}")
        print()


class QuestaBackend(SimulatorBackend):
    """Mentor Questa/Modelsim backend (stub — requires Questa installation)."""

    def name(self) -> str:
        return "questa"

    def compile(self, files: List[str], output: str) -> bool:
        tb = ROOT / "tb" / "subsystem" / "tb_subsystem.sv"
        all_files = files + [str(tb)]
        self._print_file_list(all_files)

        lib_dir = Path(output).parent / "work"
        lib_dir.mkdir(parents=True, exist_ok=True)

        # Create a compile script
        do_file = Path(output).parent / "compile.do"
        with open(do_file, 'w') as f:
            f.write(f"vlib {lib_dir}\n")
            f.write(f"vmap work {lib_dir}\n")
            for sv_file in all_files:
                f.write(f"vlog -sv -work work {sv_file}\n")
            f.write(f"vopt +acc work.tb_subsystem -o {output}_opt\n")

        result = subprocess.run(
            ["vsim", "-c", "-do", f"do {do_file}; quit"],
            capture_output=True, text=True
        )
        print(result.stdout)
        if result.stderr:
            print("STDERR:", result.stderr)
        return result.returncode == 0

    def run(self, binary: str, vcd: str) -> bool:
        do_file = Path(binary).parent / "simulate.do"
        with open(do_file, 'w') as f:
            f.write(f"vsim {binary}_opt\n")
            f.write(f"log -r /*\n")
            f.write(f"add wave -r /*\n")
            f.write(f"run -all\n")
            f.write("quit\n")

        result = subprocess.run(
            ["vsim", "-c", "-do", f"do {do_file}"],
            capture_output=True, text=True
        )
        print(result.stdout)
        if result.stderr:
            print("STDERR:", result.stderr)
        return result.returncode == 0

    def _print_file_list(self, files: List[str]):
        print("Questa files:")
        for f in files:
            print(f"  {f}")
        print()


class VerilatorBackend(SimulatorBackend):
    """Verilator backend (stub — for lint + fast sim)."""

    def name(self) -> str:
        return "verilator"

    def compile(self, files: List[str], output: str) -> bool:
        tb = ROOT / "tb" / "subsystem" / "tb_subsystem.sv"
        all_files = files + [str(tb)]
        self._print_file_list(all_files)

        # Verilator lint mode (--lint-only)
        cmd = ["verilator", "--lint-only", "-sv"] + all_files
        result = subprocess.run(cmd, capture_output=True, text=True)
        print(result.stdout)
        if result.stderr:
            print("STDERR:", result.stderr)
        return result.returncode == 0

    def run(self, binary: str, vcd: str) -> bool:
        print("Verilator run not implemented — use --lint for lint checks")
        return True

    def _print_file_list(self, files: List[str]):
        print("Verilator files:")
        for f in files:
            print(f"  {f}")
        print()


# ============================================================================
# Backend registry
# ============================================================================
BACKENDS = {
    "iverilog": IVerilogBackend,
    "questa": QuestaBackend,
    "verilator": VerilatorBackend,
}


def get_backend(name: str = "iverilog") -> SimulatorBackend:
    cls = BACKENDS.get(name.lower())
    if not cls:
        print(f"Unknown simulator '{name}'. Available: {list(BACKENDS.keys())}")
        sys.exit(1)
    return cls()


def rtl_files_list(spec_path: Optional[str] = None):
    """Print RTL files."""
    files = get_rtl_files_from_spec(spec_path)
    print("RTL files:")
    for f in files:
        print(f"  {f}")


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Subsystem build and simulation")
    parser.add_argument("action", nargs="?", default="all",
                        choices=["compile", "sim", "all", "rtl"],
                        help="Action to perform")
    parser.add_argument("--spec", "-s", default=str(DEFAULT_SPEC),
                        help="Subsystem spec YAML path")
    parser.add_argument("--simulator", default="iverilog",
                        choices=list(BACKENDS.keys()),
                        help="Simulator backend")

    args = parser.parse_args()

    # Resolve spec
    spec_path = args.spec if os.path.exists(args.spec) else None

    if args.action == "rtl":
        rtl_files_list(spec_path)
        return

    # Get backend
    backend = get_backend(args.simulator)
    rtl_files = get_rtl_files_from_spec(spec_path)

    # Build paths
    output_bin = str(BUILD_DIR / "subsystem_sim")
    output_vcd = str(BUILD_DIR / "tb_subsystem.vcd")
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    if args.action in ("compile", "all"):
        if not backend.compile(rtl_files, output_bin):
            sys.exit(1)

    if args.action in ("sim", "all"):
        if not backend.run(output_bin, output_vcd):
            sys.exit(1)


if __name__ == "__main__":
    main()
