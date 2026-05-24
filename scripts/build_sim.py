#!/usr/bin/env python3
"""
Compile script for the subsystem integration project.
Builds the complete design with iverilog and runs the testbench.
"""

import subprocess
import sys
import os
from pathlib import Path


def get_rtl_files():
    """Get all RTL source files in correct order (bottom-up)."""
    base = Path(__file__).parent.parent / "rtl"
    files = [
        # Clock & Reset
        base / "clk" / "clk_rst_gen.sv",
        # Bus
        base / "bus" / "apb_crossbar.sv",
        # Address decoder (optional, for standalone testing)
        # base / "decoder" / "addr_decoder.sv",
        # IRQ Controller
        base / "irq" / "irq_controller.sv",
        # IPs
        base / "ips" / "ot_dma" / "ot_dma_core.sv",
        base / "ips" / "i2c_controller" / "i2c_controller.sv",
        base / "ips" / "gpio_ctrl.sv",
        # Integration
        base / "integration" / "subsystem_top.sv",
    ]
    return [str(f) for f in files if f.exists()]


def compile_design(output="build/subsystem_sim"):
    """Compile the design with iverilog."""
    rtl_files = get_rtl_files()
    tb_file = str(Path(__file__).parent.parent / "tb" / "subsystem" / "tb_subsystem.sv")

    all_files = rtl_files + [tb_file]

    print("RTL files:")
    for f in all_files:
        print(f"  {f}")
    print()

    # Create build directory
    Path(output).parent.mkdir(parents=True, exist_ok=True)

    cmd = ["iverilog", "-o", output, "-g2005-sv"] + all_files
    print(f"Command: {' '.join(cmd)}\n")

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print("COMPILE FAILED:")
        print(result.stderr)
        return False

    print("COMPILE SUCCESS")
    return True


def run_sim(binary="build/subsystem_sim", vcd="build/tb_subsystem.vcd"):
    """Run the simulation with vvp."""
    cmd = ["vvp", binary, f"+vcd_file={vcd}"]
    print(f"\nRunning: {' '.join(cmd)}\n")

    result = subprocess.run(cmd, capture_output=True, text=True)
    print(result.stdout)
    if result.stderr:
        print("STDERR:", result.stderr)

    return result.returncode == 0


def main():
    args = sys.argv[1:]
    action = args[0] if args else "all"

    if action in ("compile", "all"):
        if not compile_design():
            sys.exit(1)

    if action in ("sim", "all"):
        if not run_sim():
            sys.exit(1)

    if action == "rtl":
        print("RTL files:")
        for f in get_rtl_files():
            print(f"  {f}")


if __name__ == "__main__":
    main()
