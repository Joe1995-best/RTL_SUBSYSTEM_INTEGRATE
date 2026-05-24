#!/usr/bin/env python3
"""
Subsystem-Level RTL Mutation Engine

Extends the IP-level mutation from RTL_BUG_INJECT with subsystem-specific
mutation operators that target interconnect, integration, and cross-IP bugs.

Subsystem Mutation Operators:
  SS-BUS   : Master-to-slave routing map corruption (difficulty: 96)
  SS-IRQ   : Interrupt source ID mapping swap (difficulty: 85)
  SS-RST   : Reset release order inversion (difficulty: 75)
  SS-CDC   : Clock domain crosser removal (difficulty: 88)
  SS-DMA   : DMA read/write channel crossover (difficulty: 92)
  SS-CONN  : IP port cross-connection (difficulty: 98)
  SS-BASE  : Base address offset corruption (difficulty: 94)
  SS-PARAM  : IP parameter mismatch (difficulty: 80)
  SS-CLK   : Clock domain misassignment (difficulty: 90)

Usage:
    python subsystem_mutator.py inject --spec subsystem_spec_example.yml --target rtl/
    python subsystem_mutator.py inject --operator SS-BUS --target rtl/
    python subsystem_mutator.py list
"""

import re
import os
import sys
import random
import argparse
import yaml
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class MutationOp:
    """A subsystem-level mutation operator."""
    name: str
    category: str
    description: str
    difficulty: int  # 0-100
    file_patterns: list  # glob patterns to match target files
    apply_fn: callable = field(default=None, repr=False)


class SubsystemMutator:
    """Subsystem-level RTL mutation engine."""

    def __init__(self, spec_path: Optional[str] = None):
        self.spec = None
        if spec_path:
            with open(spec_path) as f:
                self.spec = yaml.safe_load(f)

        self.operators = self._define_operators()
        self.log = []

    def _define_operators(self) -> list:
        """Define all subsystem-level mutation operators."""
        ops = []

        # ------------------------------------------------------------------
        # SS-BUS: Master-to-slave routing map corruption
        # ------------------------------------------------------------------
        def apply_ss_bus(content, filepath):
            """Swap two slave addresses in the APB crossbar parameter list."""
            if "apb_crossbar" not in content and "SLAVE_ADDRS" not in content:
                return content, False

            # Find SLAVE_ADDRS parameter array
            pattern = r"(32'h[0-9A-Fa-f_]+)"
            matches = list(re.finditer(pattern, content))
            if len(matches) < 4:  # Need at least 2 slave addrs + original values
                return content, False

            # Find the SLAVE_ADDRS block
            addrs_block = re.search(
                r"SLAVE_ADDRS\s*\[.*?\]\s*=\s*'?\{([^}]+)\}",
                content, re.DOTALL
            )
            if not addrs_block:
                return content, False

            addr_list = re.findall(r"32'h[0-9A-Fa-f_]+", addrs_block.group(1))
            if len(addr_list) < 2:
                return content, False

            # Swap first two slave addresses
            mutated = list(addr_list)
            mutated[0], mutated[1] = mutated[1], mutated[0]

            new_block = addrs_block.group(0)
            for i, addr in enumerate(addr_list):
                new_block = new_block.replace(addr, mutated[i], 1)

            result = content[:addrs_block.start()] + new_block + content[addrs_block.end():]
            self.log.append(f"SS-BUS: Swapped slave addresses {addr_list[0]} <-> {addr_list[1]}")
            return result, True

        ops.append(MutationOp(
            name="SS-BUS", category="bus_interconnect",
            description="Swap master-to-slave routing in APB crossbar address map",
            difficulty=96,
            file_patterns=["*crossbar*", "*xbar*"],
            apply_fn=apply_ss_bus
        ))

        # ------------------------------------------------------------------
        # SS-BASE: Base address offset corruption
        # ------------------------------------------------------------------
        def apply_ss_base(content, filepath):
            """Shift a slave base address by a small offset."""
            if "base_addr" not in content and "BASE" not in content:
                return content, False

            pattern = r"(32'h)([0-9A-Fa-f_]+)"
            matches = list(re.finditer(pattern, content))

            # Find addresses in the 0x4xxx_xxxx peripheral range
            periph_addrs = [(m.start(), m.end(), m.group(0))
                           for m in matches
                           if "4000" in m.group(0) or "4001" in m.group(0) or "4002" in m.group(0)]

            if not periph_addrs:
                return content, False

            # Pick a random peripheral address and shift it
            idx = random.randint(0, len(periph_addrs) - 1)
            start, end, orig = periph_addrs[idx]

            # Parse hex value and add small offset
            hex_val = orig.replace("32'h", "").replace("_", "")
            val = int(hex_val, 16)
            shift = random.choice([0x100, 0x200, 0x400, 0x800, -0x100, -0x200])
            new_val = (val + shift) & 0xFFFFFFFF
            new_addr = f"32'h{new_val:08X}"

            result = content[:start] + new_addr + content[end:]
            self.log.append(f"SS-BASE: Shifted address {orig} -> {new_addr} (delta=0x{shift:X})")
            return result, True

        ops.append(MutationOp(
            name="SS-BASE", category="address_map",
            description="Corrupt slave base address by small offset",
            difficulty=94,
            file_patterns=["*crossbar*", "*addr*", "*decoder*"],
            apply_fn=apply_ss_base
        ))

        # ------------------------------------------------------------------
        # SS-IRQ: Interrupt source ID mapping swap
        # ------------------------------------------------------------------
        def apply_ss_irq(content, filepath):
            """Swap two interrupt source lines in the IRQ source mapping."""
            if "irq_sources" not in content and "IRQ_SRC" not in content:
                return content, False

            # Find IRQ source assignment block (assign irq_sources = '{...})
            pattern = r"assign\s+irq_sources\s*=\s*'?\{([^}]+)\}"
            match = re.search(pattern, content, re.DOTALL)
            if not match:
                return content, False

            block = match.group(1)
            lines = [l.strip() for l in block.split(",") if l.strip() and not l.strip().startswith("//")]

            if len(lines) < 2:
                return content, False

            # Swap two non-zero entries
            non_zero = [(i, l) for i, l in enumerate(lines) if "1'b1" in l or "1'b0" not in l[:10]]
            if len(non_zero) < 2:
                return content, False

            idx_a, idx_b = random.sample(range(len(non_zero)), 2)
            i_a, line_a = non_zero[idx_a]
            i_b, line_b = non_zero[idx_b]

            lines[i_a], lines[i_b] = lines[i_b], lines[i_a]

            new_block = ",\n    ".join(lines)
            new_assign = f"assign irq_sources = '{{\n    {new_block}\n  }}"
            result = content[:match.start()] + new_assign + content[match.end():]
            self.log.append(f"SS-IRQ: Swapped IRQ sources line {i_a} <-> {i_b}")
            return result, True

        ops.append(MutationOp(
            name="SS-IRQ", category="interrupt",
            description="Swap interrupt source ID mapping in vector assignment",
            difficulty=85,
            file_patterns=["*subsystem_top*", "*irq*", "*integration*"],
            apply_fn=apply_ss_irq
        ))

        # ------------------------------------------------------------------
        # SS-RST: Reset release order inversion
        # ------------------------------------------------------------------
        def apply_ss_rst(content, filepath):
            """Invert the reset release order comment or delay values."""
            if "reset_order" not in content and "release_order" not in content:
                return content, False

            # Swap two reset order entries
            pattern = r"(reset_order|release_order):\s*\n((?:\s*-\s*.+\n)+)"
            match = re.search(pattern, content)
            if not match:
                return content, False

            entries = re.findall(r"- (.+)", match.group(2))
            if len(entries) < 2:
                return content, False

            # Reverse the order
            entries.reverse()
            new_block = match.group(1) + ":\n"
            for e in entries:
                new_block += f"      - {e}\n"

            result = content[:match.start()] + new_block + content[match.end():]
            self.log.append(f"SS-RST: Reversed reset release order: {entries}")
            return result, True

        ops.append(MutationOp(
            name="SS-RST", category="reset",
            description="Invert reset release sequence order",
            difficulty=75,
            file_patterns=["*subsystem*", "*reset*", "*rst*"],
            apply_fn=apply_ss_rst
        ))

        # ------------------------------------------------------------------
        # SS-CDC: Clock domain crosser removal (comment out sync stages)
        # ------------------------------------------------------------------
        def apply_ss_cdc(content, filepath):
            """Remove or comment out a CDC synchronizer stage."""
            if "sync" not in content.lower() and "cdc" not in content.lower():
                return content, False

            # Find 2-FF synchronizer pattern
            pattern = r"(rstn_sync[01]\s*<=)"
            matches = list(re.finditer(pattern, content))
            if not matches:
                # Try alternative sync pattern
                pattern2 = r"(always_ff\s*\(.*?begin.*?end\s*end)"
                match2 = re.search(pattern2, content, re.DOTALL)
                if match2 and "sync" in match2.group(0).lower():
                    # Comment out the sync block
                    commented = "/* CDC_MUTATION_REMOVED: " + match2.group(0) + " */"
                    result = content[:match2.start()] + commented + content[match2.end():]
                    self.log.append("SS-CDC: Commented out CDC synchronizer block")
                    return result, True
                return content, False

            # Comment out one sync stage
            m = matches[-1]  # Last sync assignment
            result = content[:m.start()] + "// " + content[m.start():m.end()] + " '0; // CDC mutation" + content[m.end():]
            self.log.append("SS-CDC: Removed one CDC sync stage")
            return result, True

        ops.append(MutationOp(
            name="SS-CDC", category="clock_domain",
            description="Remove or bypass a clock domain crossing synchronizer",
            difficulty=88,
            file_patterns=["*clk*", "*sync*", "*cdc*", "*crossbar*"],
            apply_fn=apply_ss_cdc
        ))

        # ------------------------------------------------------------------
        # SS-DMA: DMA read/write channel crossover
        # ------------------------------------------------------------------
        def apply_ss_dma(content, filepath):
            """Swap DMA source and destination address register names."""
            if "src_addr" not in content and "dst_addr" not in content:
                return content, False

            # In the DMA host address mux, swap src/dst selection
            pattern = r"(src_addr_lo_q\s*:\s*dst_addr_lo_q)"
            match = re.search(pattern, content)
            if match:
                swapped = "dst_addr_lo_q : src_addr_lo_q"
                result = content[:match.start()] + swapped + content[match.end():]
                self.log.append("SS-DMA: Swapped DMA src/dst address in host mux")
                return result, True

            # Alternative: swap in always_ff
            pattern2 = r"(src_addr_lo_q\s*<=\s*pwdata;)"
            match2 = re.search(pattern2, content)
            if match2:
                result = content[:match2.start()] + "dst_addr_lo_q <= pwdata; // DMA mutation" + content[match2.end():]
                self.log.append("SS-DMA: Corrupted DMA src_addr write to dst_addr")
                return result, True

            return content, False

        ops.append(MutationOp(
            name="SS-DMA", category="data_path",
            description="Cross-connect DMA read/write source/destination channels",
            difficulty=92,
            file_patterns=["*dma*", "*ot_dma*"],
            apply_fn=apply_ss_dma
        ))

        # ------------------------------------------------------------------
        # SS-CONN: IP port cross-connection
        # ------------------------------------------------------------------
        def apply_ss_conn(content, filepath):
            """Swap two IP port connections in the top-level wiring."""
            if "u_i2c_ctrl" not in content and "u_gpio" not in content:
                return content, False

            # Swap s_psel connections between two IPs
            pattern = r"\.psel\s*\(\s*s_psel\[(\d+)\]\s*\)"
            matches = list(re.finditer(pattern, content))
            if len(matches) < 2:
                return content, False

            # Pick two different slave selects and swap them
            m_a, m_b = matches[0], matches[1]
            if m_a.group(1) == m_b.group(1):
                return content, False

            # Swap the indices
            new_a = m_a.group(0).replace(f"s_psel[{m_a.group(1)}]", f"s_psel[{m_b.group(1)}]")
            new_b = m_b.group(0).replace(f"s_psel[{m_b.group(1)}]", f"s_psel[{m_a.group(1)}]")

            result = content[:m_a.start()] + new_a + content[m_a.end():m_b.start()] + new_b + content[m_b.end():]
            self.log.append(f"SS-CONN: Swapped psel connection between slave {m_a.group(1)} and {m_b.group(1)}")
            return result, True

        ops.append(MutationOp(
            name="SS-CONN", category="integration",
            description="Cross-connect IP port wiring (e.g., swap slave selects)",
            difficulty=98,
            file_patterns=["*subsystem_top*", "*top*", "*integration*"],
            apply_fn=apply_ss_conn
        ))

        # ------------------------------------------------------------------
        # SS-PARAM: IP parameter mismatch
        # ------------------------------------------------------------------
        def apply_ss_param(content, filepath):
            """Corrupt an IP instantiation parameter value."""
            # Find module instantiation with parameters
            pattern = r"#\(\s*\.\w+\s*\(\s*(\d+)\s*\)"
            matches = list(re.finditer(pattern, content))
            if not matches:
                return content, False

            m = random.choice(matches)
            orig_val = int(m.group(1))
            # Change to a different plausible value
            candidates = [1, 2, 4, 8, 12, 16, 32, 64]
            new_val = random.choice([v for v in candidates if v != orig_val] or [orig_val + 1])
            new_str = m.group(0).replace(str(orig_val), str(new_val))

            result = content[:m.start()] + new_str + content[m.end():]
            self.log.append(f"SS-PARAM: Changed parameter {orig_val} -> {new_val}")
            return result, True

        ops.append(MutationOp(
            name="SS-PARAM", category="integration",
            description="Corrupt IP instantiation parameter (e.g., ADDR_WIDTH, DATA_WIDTH)",
            difficulty=80,
            file_patterns=["*subsystem_top*", "*top*", "*integration*"],
            apply_fn=apply_ss_param
        ))

        # ------------------------------------------------------------------
        # SS-CLK: Clock domain misassignment
        # ------------------------------------------------------------------
        def apply_ss_clk(content, filepath):
            """Connect an IP to the wrong clock signal."""
            if "core_clk" not in content:
                return content, False

            # In an IP instantiation, replace core_clk with ext_clk (bypass divider)
            pattern = r"\.clk\s*\(\s*core_clk\s*\)"
            matches = list(re.finditer(pattern, content))
            if not matches:
                return content, False

            m = random.choice(matches)
            result = content[:m.start()] + ".clk(ext_clk) // CLK mutation: bypass divider" + content[m.end():]
            self.log.append("SS-CLK: Bypassed clock divider for one IP")
            return result, True

        ops.append(MutationOp(
            name="SS-CLK", category="clock_domain",
            description="Connect IP to wrong clock (bypass divider or wrong domain)",
            difficulty=90,
            file_patterns=["*subsystem_top*", "*top*", "*integration*"],
            apply_fn=apply_ss_clk
        ))

        return ops

    def list_operators(self):
        """Print all available mutation operators."""
        print(f"\n{'='*60}")
        print(f" Subsystem-Level Mutation Operators ({len(self.operators)} total)")
        print(f"{'='*60}")
        print(f" {'Name':<10} {'Diff':<6} {'Category':<20} {'Description'}")
        print(f" {'-'*10} {'-'*6} {'-'*20} {'-'*30}")

        for op in sorted(self.operators, key=lambda x: -x.difficulty):
            print(f" {op.name:<10} {op.difficulty:<6} {op.category:<20} {op.description}")

        print(f"{'='*60}\n")

    def inject(self, target_dir: str, operator_name: Optional[str] = None,
               output_dir: Optional[str] = None) -> dict:
        """
        Inject mutations into RTL files.

        Args:
            target_dir: Directory containing RTL files
            operator_name: Specific operator to use (None = random)
            output_dir: Directory for mutated files (None = overwrite in-place)

        Returns:
            dict with mutation results
        """
        target_path = Path(target_dir)
        if not target_path.exists():
            print(f"Error: Target directory '{target_dir}' does not exist")
            return {"error": "target_not_found"}

        # Select operator
        if operator_name:
            op = next((o for o in self.operators if o.name == operator_name), None)
            if not op:
                print(f"Error: Unknown operator '{operator_name}'")
                print("Available:", [o.name for o in self.operators])
                return {"error": "unknown_operator"}
        else:
            op = random.choice(self.operators)

        # Find matching files
        matched_files = []
        for pattern in op.file_patterns:
            matched_files.extend(target_path.rglob(pattern))
            matched_files.extend(target_path.rglob(f"*{pattern}*"))

        # Also check all .sv files
        if not matched_files:
            matched_files = list(target_path.rglob("*.sv"))

        if not matched_files:
            print(f"No matching files found for {op.name}")
            return {"error": "no_files"}

        # Select target file (prefer integration/top files)
        target_file = None
        for f in sorted(matched_files, key=lambda x: x.name):
            if any(kw in f.name.lower() for kw in ["top", "subsystem", "integration"]):
                target_file = f
                break
        if not target_file:
            target_file = random.choice(matched_files)

        # Read and mutate
        content = target_file.read_text(encoding="utf-8")
        mutated_content, success = op.apply_fn(content, str(target_file))

        if not success:
            print(f"Operator {op.name} could not be applied to {target_file.name}")
            return {"error": "mutation_failed", "file": str(target_file)}

        # Write mutated file
        if output_dir:
            out_path = Path(output_dir)
            out_path.mkdir(parents=True, exist_ok=True)
            out_file = out_path / target_file.name
        else:
            out_file = target_file

        out_file.write_text(mutated_content, encoding="utf-8")

        result = {
            "operator": op.name,
            "category": op.category,
            "difficulty": op.difficulty,
            "file": str(target_file),
            "output_file": str(out_file),
            "log": self.log[-1] if self.log else "No log"
        }

        print(f"\n[MUTATION] {op.name} (difficulty: {op.difficulty})")
        print(f"  Target: {target_file}")
        print(f"  Output: {out_file}")
        print(f"  Detail: {result['log']}\n")

        return result


def main():
    parser = argparse.ArgumentParser(description="Subsystem-Level RTL Mutation Engine")
    subparsers = parser.add_subparsers(dest="command", help="Command")

    # list command
    subparsers.add_parser("list", help="List all mutation operators")

    # inject command
    inject_parser = subparsers.add_parser("inject", help="Inject a mutation")
    inject_parser.add_argument("--target", "-t", required=True, help="Target RTL directory")
    inject_parser.add_argument("--operator", "-o", help="Specific operator (default: random)")
    inject_parser.add_argument("--spec", "-s", help="Subsystem spec YAML file")
    inject_parser.add_argument("--output", help="Output directory for mutated files")
    inject_parser.add_argument("--all", action="store_true", help="Inject all operators")

    args = parser.parse_args()

    if args.command == "list":
        mutator = SubsystemMutator()
        mutator.list_operators()

    elif args.command == "inject":
        mutator = SubsystemMutator(args.spec)

        if args.all:
            results = []
            for op in mutator.operators:
                r = mutator.inject(args.target, op.name, args.output)
                results.append(r)
            print(f"\n{'='*40}")
            print(f" Injected {sum(1 for r in results if 'error' not in r)}/{len(results)} mutations")
            print(f"{'='*40}")
        else:
            mutator.inject(args.target, args.operator, args.output)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
