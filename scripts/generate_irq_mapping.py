#!/usr/bin/env python3
"""
IRQ Mapping Generator for RTL_SUBSYSTEM_INTEGRATE.

Generates the IRQ source assignment block from subsystem_spec.yml.

This prevents the common error of mis-assigning interrupt source bits
when adding/removing IPs or changing the IRQ controller configuration.

Usage:
    python scripts/generate_irq_mapping.py \
        --spec schemas/subsystem/subsystem_spec_example.yml \
        --output rtl/integration/irq_mapping.sv

    # Print to stdout
    python scripts/generate_irq_mapping.py \
        --spec schemas/subsystem/subsystem_spec_example.yml
"""

import sys
import os
from pathlib import Path
from typing import Optional

try:
    import yaml
except ImportError:
    print("ERROR: pyyaml is required. Run: pip install pyyaml")
    sys.exit(1)


def generate_irq_mapping(spec_path: str) -> str:
    """Generate SystemVerilog IRQ source mapping from spec YAML."""
    with open(spec_path) as f:
        spec = yaml.safe_load(f)

    interrupts = spec.get("interrupts", {})
    controller = interrupts.get("controller", {})

    num_sources = controller.get("num_sources", 8)
    triggers = controller.get("trigger_types", [])

    # Build a mapping from bit position to source info
    # Assign sources in the order they are listed (bit 0 = first source)
    source_signals = []
    reserved_count = 0

    for i in range(num_sources):
        if i < len(triggers):
            t = triggers[i]
            name = t.get("name", f"src_{i}")
            source_ip = t.get("source_ip", "")

            # Derive the signal name from the spec
            # First try explicit 'signal' field, then fallback to <ip>_intr_<name>
            signal = t.get("signal", "")
            if not signal:
                signal = f"{source_ip}_intr_{name}"
            source_signals.append({
                "signal": signal,
                "name": name,
                "bit": i,
                "reserved": False,
            })
        else:
            reserved_count += 1
            source_signals.append({
                "signal": "1'b0",
                "name": f"reserved_{i}",
                "bit": i,
                "reserved": True,
            })

    # Generate trigger_type_i packed assignment
    # 2 bits per source: 00=level_high, 01=level_low, 10=edge_rising, 11=edge_falling
    trigger_map = {
        "level_high": "2'b00",
        "level_low": "2'b01",
        "edge_rising": "2'b10",
        "edge_falling": "2'b11",
    }

    trigger_bits = []
    for s in source_signals:
        if s["reserved"]:
            trigger_bits.append("2'b00")  # reserved: level_high (ignored)
        else:
            t = triggers[s["bit"]]
            trig = t.get("trigger", "level_high")
            trigger_bits.append(trigger_map.get(trig, "2'b00"))

    # Generate priority_i packed assignment
    # 4 bits per source
    priority_bits = []
    for s in source_signals:
        if s["reserved"]:
            priority_bits.append("4'h7")  # reserved: lowest priority
        else:
            pri = str(triggers[s["bit"]].get("priority", 7))
            priority_bits.append(f"4'h{int(pri) & 0xF:X}")

    # Generate the SystemVerilog code
    lines = []
    lines.append("//******************************************************************************")
    lines.append("// IRQ Source Mapping — Auto-generated from subsystem_spec.yml")
    lines.append(f"// Source: {spec_path}")
    lines.append(f"// Generated: {__file__}")
    lines.append("//******************************************************************************")
    lines.append("//")
    lines.append("// DO NOT EDIT BY HAND — Regenerate with:")
    lines.append(f"//   python {__file__} --spec {spec_path} --output rtl/integration/irq_mapping.sv")
    lines.append("//******************************************************************************")
    lines.append("")

    # irq_sources assignment
    lines.append("// IRQ sources mapping (bit position -> IP interrupt)")
    lines.append("// Generated from subsystem_spec.yml interrupt list")
    lines.append("wire [7:0] irq_sources;")
    lines.append("assign irq_sources = '{")
    for s in reversed(source_signals):  # MSB-first for packed array
        sig = s["signal"]
        comment = f"// [{s['bit']}]: {s['name']}"
        if s["reserved"]:
            comment += " (reserved)"
        lines.append(f"    {sig:45} {comment},")
    lines.append("  };")
    lines.append("")

    # trigger_type assignment
    lines.append("// Trigger types: 2 bits per source, packed as [15:0]")
    lines.append("//   00=level_high, 01=level_low, 10=edge_rising, 11=edge_falling")
    trig_concat = "{" + ", ".join(reversed(trigger_bits)) + "}"
    lines.append(f"wire [15:0] irq_trig_type;")
    lines.append(f"assign irq_trig_type = {trig_concat};")
    lines.append("")

    # priority assignment
    lines.append("// Priority: 4 bits per source, packed as [31:0]")
    lines.append("//   Lower value = higher priority")
    pri_concat = "{" + ", ".join(reversed(priority_bits)) + "}"
    lines.append(f"wire [31:0] irq_priority;")
    lines.append(f"assign irq_priority = {pri_concat};")
    lines.append("")

    # Source declaration wrappers (for IPs that don't have them in the top)
    lines.append("// NOTE: These signals must be declared in the enclosing module.")
    lines.append("// The generator does not add wire declarations — add them manually")
    lines.append("// or use the generate_top.py script for full auto-generation.")
    lines.append("")

    return "\n".join(lines)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Generate IRQ mapping SV from spec YAML")
    parser.add_argument("--spec", "-s",
                        default="schemas/subsystem/subsystem_spec_example.yml",
                        help="Subsystem spec YAML file")
    parser.add_argument("--output", "-o", help="Output SV file (default: stdout)")

    args = parser.parse_args()

    spec_path = args.spec
    if not os.path.exists(spec_path):
        # Try relative to project root
        root_spec = Path(__file__).parent.parent / spec_path
        if root_spec.exists():
            spec_path = str(root_spec)
        else:
            print(f"ERROR: Spec file not found: {spec_path}")
            sys.exit(1)

    sv_code = generate_irq_mapping(spec_path)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(sv_code)
        print(f"IRQ mapping written to {out_path}")
    else:
        print(sv_code)


if __name__ == "__main__":
    main()
