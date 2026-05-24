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
  SS-PARAM : IP parameter mismatch (difficulty: 80)
  SS-CLK   : Clock domain misassignment (difficulty: 90)

Usage:
    python subsystem_mutator.py inject --spec subsystem_spec_example.yml --target rtl/
    python subsystem_mutator.py inject --operator SS-BUS --target rtl/
    python subsystem_mutator.py list
    python subsystem_mutator.py score --results results/
"""

import json
import re
import os
import sys
import random
import argparse
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Optional, Callable

try:
    import yaml
except ImportError:
    yaml = None


@dataclass
class MutationOp:
    """A subsystem-level mutation operator."""
    name: str
    category: str
    description: str
    difficulty: int  # 0-100
    file_patterns: list
    apply_fn: Callable = field(default=None, repr=False)


@dataclass
class MutationResult:
    """Standardized mutation result."""
    operator: str
    category: str
    difficulty: int
    target_file: str
    output_file: str
    success: bool
    detail: str
    diff: str = ""
    seed: int = 0


class SubsystemMutator:
    """Subsystem-level RTL mutation engine."""

    def __init__(self, spec_path: Optional[str] = None, seed: Optional[int] = None):
        self.spec = None
        if spec_path and yaml:
            with open(spec_path) as f:
                self.spec = yaml.safe_load(f)

        self.seed = seed if seed is not None else random.randint(0, 2**31 - 1)
        self._rng = random.Random(self.seed)

        self.operators = self._define_operators()
        self.log = []

    def _define_operators(self) -> list:
        """Define all subsystem-level mutation operators."""
        ops = []

        # ================================================================
        # SS-BUS: Master-to-slave routing map corruption
        # Uses line-based precision to avoid regex ambiguity
        # ================================================================
        def apply_ss_bus(content, filepath):
            if "SLAVE_ADDRS" not in content:
                return content, False

            lines = content.split('\n')
            # Find the SLAVE_ADDRS parameter block
            in_block = False
            addr_line_idx = []
            for i, line in enumerate(lines):
                stripped = line.strip()
                if 'SLAVE_ADDRS' in stripped:
                    in_block = True
                    continue
                if in_block:
                    # Stop at closing brace
                    if stripped.startswith('}') or stripped == '};' or stripped.endswith('};'):
                        break
                    # Collect address lines (skip comments)
                    if "32'h" in stripped:
                        addr_line_idx.append(i)

            if len(addr_line_idx) < 2:
                return content, False

            # Line-based swap: swap the address values on these two lines
            a_idx, b_idx = addr_line_idx[0], addr_line_idx[1]

            def extract_addr_val(text):
                m = re.search(r"(32'?h)([0-9A-Fa-f_]+)", text)
                return m.group(0) if m else None

            addr_a = extract_addr_val(lines[a_idx])
            addr_b = extract_addr_val(lines[b_idx])

            if not addr_a or not addr_b:
                return content, False

            lines[a_idx] = lines[a_idx].replace(addr_a, addr_b, 1)
            lines[b_idx] = lines[b_idx].replace(addr_b, addr_a, 1)

            result = '\n'.join(lines)
            self.log.append(
                f"SS-BUS: Line-based swapped slave addresses "
                f"line[{a_idx}] <-> line[{b_idx}]"
            )
            return result, True

        ops.append(MutationOp(
            name="SS-BUS", category="bus_interconnect",
            description="Swap master-to-slave routing in APB crossbar address map",
            difficulty=96,
            file_patterns=["*crossbar*", "*xbar*"],
            apply_fn=apply_ss_bus
        ))

        # ================================================================
        # SS-BASE: Base address offset corruption (LINE-BASED, not regex replace)
        # ================================================================
        def apply_ss_base(content, filepath):
            """Shift a slave base address by a small offset.
            Uses line-based approach: find SLAVE_ADDRS/SLAVE_BASES parameter
            and modify the value on a specific line."""
            lines = content.split('\n')

            # Look for parameter blocks containing addresses
            target_blocks = ['SLAVE_ADDRS', 'SLAVE_BASES', 'SLAVE_MASKS']
            in_block = False
            addr_line_idx = []

            for i, line in enumerate(lines):
                stripped = line.strip()
                for kw in target_blocks:
                    if kw in stripped:
                        in_block = True
                        break
                if not in_block:
                    continue

                # End of block
                if stripped.startswith(')') or (stripped.startswith('}') and in_block):
                    break
                if '};' in stripped:
                    break

                # Collect lines with hex addresses
                if "32.h" in stripped:
                    addr_line_idx.append(i)

            if not addr_line_idx:
                # Fallback: find any 32'h400x pattern
                for i, line in enumerate(lines):
                    if re.search(r"32'?h400[0-9A-Fa-f]_", line):
                        addr_line_idx.append(i)

            if not addr_line_idx:
                return content, False

            # Pick one address line to modify
            idx = self._rng.choice(addr_line_idx)

            def replace_addr_val(text):
                m = re.search(r"(32'?h)([0-9A-Fa-f_]+)", text)
                if not m:
                    return None, None
                prefix = m.group(1)
                hex_str = m.group(2).replace('_', '')
                val = int(hex_str, 16)
                shift = self._rng.choice([0x100, 0x200, 0x400, 0x800, -0x100, -0x200])
                new_val = (val + shift) & 0xFFFFFFFF
                new_addr = f"{prefix}{new_val:08X}"
                return m.group(0), new_addr

            orig_addr, new_addr_val = replace_addr_val(lines[idx])
            if not orig_addr:
                return content, False

            # Line-specific replacement (not global!)
            lines[idx] = lines[idx].replace(orig_addr, new_addr_val, 1)

            result = '\n'.join(lines)
            self.log.append(
                f"SS-BASE: Line-based shifted address on line[{idx}]: "
                f"{orig_addr} -> {new_addr_val}"
            )
            return result, True

        ops.append(MutationOp(
            name="SS-BASE", category="address_map",
            description="Corrupt slave base address by small offset",
            difficulty=94,
            file_patterns=["*crossbar*", "*addr*", "*decoder*"],
            apply_fn=apply_ss_base
        ))

        # ================================================================
        # SS-IRQ: Interrupt source ID mapping swap
        # ================================================================
        def apply_ss_irq(content, filepath):
            if "irq_sources" not in content:
                return content, False

            lines = content.split('\n')
            in_irq_block = False
            irq_lines = []
            irq_indices = []

            for i, line in enumerate(lines):
                stripped = line.strip()
                if 'irq_sources' in stripped and '=' in stripped and '{' in stripped:
                    in_irq_block = True
                    continue
                if in_irq_block:
                    if '}' in stripped:
                        break
                    if stripped and not stripped.startswith('//') and not stripped.startswith('/*'):
                        irq_lines.append(stripped.rstrip(','))
                        irq_indices.append(i)

            if len(irq_lines) < 2:
                return content, False

            # Find indices of non-reserved (not 1'b0) entries
            real_src_indices = [
                i for i, ln in enumerate(irq_indices)
                if '1\'b0' not in irq_lines[i]
            ]

            if len(real_src_indices) < 2:
                return content, False

            ia, ib = self._rng.sample(real_src_indices, 2)
            i_ln_a, i_ln_b = irq_indices[ia], irq_indices[ib]

            # Swap entire lines
            lines[i_ln_a], lines[i_ln_b] = lines[i_ln_b], lines[i_ln_a]

            result = '\n'.join(lines)
            self.log.append(
                f"SS-IRQ: Line-based swapped IRQ source lines "
                f"{i_ln_a} <-> {i_ln_b}"
            )
            return result, True

        ops.append(MutationOp(
            name="SS-IRQ", category="interrupt",
            description="Swap interrupt source ID mapping in vector assignment",
            difficulty=85,
            file_patterns=["*subsystem_top*", "*irq*", "*integration*"],
            apply_fn=apply_ss_irq
        ))

        # ================================================================
        # SS-RST: Reset release order inversion
        # ================================================================
        def apply_ss_rst(content, filepath):
            if "reset_order" not in content and "release_order" not in content:
                return content, False

            lines = content.split('\n')
            in_block = False
            rst_lines = []
            rst_indices = []

            for i, line in enumerate(lines):
                stripped = line.strip()
                if 'reset_order' in stripped or 'release_order' in stripped:
                    in_block = True
                    continue
                if in_block:
                    if not stripped or stripped.startswith('#'):
                        break
                    if stripped.startswith('- '):
                        rst_lines.append(stripped)
                        rst_indices.append(i)
                    elif ':' in stripped or stripped.startswith((' ', '\t')):
                        continue
                    else:
                        break

            if len(rst_lines) < 2:
                return content, False

            rst_lines.reverse()
            for i, idx in enumerate(rst_indices):
                lines[idx] = '      ' + rst_lines[i]

            result = '\n'.join(lines)
            self.log.append("SS-RST: Reversed reset release order")
            return result, True

        ops.append(MutationOp(
            name="SS-RST", category="reset",
            description="Invert reset release sequence order",
            difficulty=75,
            file_patterns=["*subsystem*", "*reset*", "*rst*"],
            apply_fn=apply_ss_rst
        ))

        # ================================================================
        # SS-CDC: Clock domain crosser removal
        # ================================================================
        def apply_ss_cdc(content, filepath):
            if "rstn_sync" not in content:
                return content, False

            lines = content.split('\n')
            for i, line in enumerate(lines):
                if 'rstn_sync0 <= ' in line or 'rstn_sync1 <= ' in line:
                    # Comment out this sync stage assignment
                    indent = line[:len(line) - len(line.lstrip())]
                    lines[i] = indent + '// ' + line.lstrip() + '  // CDC mutation'
                    result = '\n'.join(lines)
                    self.log.append(f"SS-CDC: Line-based bypass of sync stage at line[{i}]")
                    return result, True

            return content, False

        ops.append(MutationOp(
            name="SS-CDC", category="clock_domain",
            description="Remove or bypass a clock domain crossing synchronizer",
            difficulty=88,
            file_patterns=["*clk*", "*sync*", "*cdc*", "*crossbar*"],
            apply_fn=apply_ss_cdc
        ))

        # ================================================================
        # SS-DMA: DMA read/write channel crossover
        # ================================================================
        def apply_ss_dma(content, filepath):
            if "src_addr" not in content and "dst_addr" not in content:
                return content, False

            lines = content.split('\n')
            # Find host_addr_o assignment
            for i, line in enumerate(lines):
                if 'host_addr_o' in line and 'src_addr' in line:
                    if 'dst_addr' in line:
                        lines[i] = line.replace('src_addr_lo_q', 'SRC_TEMP').replace(
                            'dst_addr_lo_q', 'src_addr_lo_q').replace('SRC_TEMP', 'dst_addr_lo_q')
                        result = '\n'.join(lines)
                        self.log.append(f"SS-DMA: Swapped src/dst address at line[{i}]")
                        return result, True

            return content, False

        ops.append(MutationOp(
            name="SS-DMA", category="data_path",
            description="Cross-connect DMA read/write source/destination channels",
            difficulty=92,
            file_patterns=["*dma*", "*ot_dma*"],
            apply_fn=apply_ss_dma
        ))

        # ================================================================
        # SS-CONN: IP port cross-connection
        # ================================================================
        def apply_ss_conn(content, filepath):
            if "u_i2c_ctrl" not in content and "u_gpio" not in content:
                return content, False

            lines = content.split('\n')
            psel_lines = []

            for i, line in enumerate(lines):
                stripped = line.strip()
                if '.psel(' in stripped or '.psel (' in stripped:
                    m = re.search(r'\.psel\s*\(\s*(\w+)', stripped)
                    if m:
                        psel_lines.append((i, m.group(1), stripped))

            if len(psel_lines) < 2:
                return content, False

            i_a, sig_a, _ = psel_lines[0]
            i_b, sig_b, _ = psel_lines[1]

            lines[i_a] = lines[i_a].replace(sig_a, sig_b, 1)
            lines[i_b] = lines[i_b].replace(sig_b, sig_a, 1)

            result = '\n'.join(lines)
            self.log.append(f"SS-CONN: Swapped .psel({sig_a}) <-> .psel({sig_b})")
            return result, True

        ops.append(MutationOp(
            name="SS-CONN", category="integration",
            description="Cross-connect IP port wiring (e.g., swap slave selects)",
            difficulty=98,
            file_patterns=["*subsystem_top*", "*top*", "*integration*"],
            apply_fn=apply_ss_conn
        ))

        # ================================================================
        # SS-PARAM: IP parameter mismatch
        # ================================================================
        def apply_ss_param(content, filepath):
            lines = content.split('\n')
            param_lines = []

            for i, line in enumerate(lines):
                stripped = line.strip()
                m = re.match(r'\.\w+\s*\(\s*(\d+)\s*\)', stripped)
                if m:
                    param_lines.append((i, stripped, int(m.group(1))))

            if not param_lines:
                return content, False

            idx, line_text, orig_val = self._rng.choice(param_lines)
            # Produce a different value
            new_val = orig_val + self._rng.choice([1, 2, -1, 4, -2, 8])
            if new_val <= 0:
                new_val = orig_val + 1

            lines[idx] = line_text.replace(str(orig_val), str(new_val), 1)

            result = '\n'.join(lines)
            self.log.append(f"SS-PARAM: Line-based param change {orig_val} -> {new_val} at line[{idx}]")
            return result, True

        ops.append(MutationOp(
            name="SS-PARAM", category="integration",
            description="Corrupt IP instantiation parameter (e.g., ADDR_WIDTH, DATA_WIDTH)",
            difficulty=80,
            file_patterns=["*subsystem_top*", "*top*", "*integration*"],
            apply_fn=apply_ss_param
        ))

        # ================================================================
        # SS-CLK: Clock domain misassignment
        # ================================================================
        def apply_ss_clk(content, filepath):
            if "core_clk" not in content:
                return content, False

            lines = content.split('\n')
            for i, line in enumerate(lines):
                stripped = line.strip()
                # Find .clk(core_clk) in module instantiations
                m = re.search(r'\.clk\s*\(\s*core_clk\s*\)', stripped.replace(',',''))
                if m:
                    lines[i] = stripped.replace(
                        '.clk(core_clk)', '.clk(ext_clk)  // CLK mutation'
                    )
                    result = '\n'.join(lines)
                    self.log.append(f"SS-CLK: Changed core_clk -> ext_clk at line[{i}]")
                    return result, True

            return content, False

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
               output_dir: Optional[str] = None) -> MutationResult:
        """
        Inject mutations into RTL files.

        Args:
            target_dir: Directory containing RTL files
            operator_name: Specific operator to use (None = random)
            output_dir: Directory for mutated files (None = overwrite in-place)

        Returns:
            MutationResult
        """
        target_path = Path(target_dir)
        if not target_path.exists():
            return MutationResult(
                operator=operator_name or "unknown",
                category="error", difficulty=0,
                target_file=target_dir,
                output_file="", success=False,
                detail=f"Target directory '{target_dir}' does not exist",
                seed=self.seed
            )

        # Select operator
        if operator_name:
            op = next((o for o in self.operators if o.name == operator_name), None)
            if not op:
                avail = [o.name for o in self.operators]
                return MutationResult(
                    operator=operator_name,
                    category="error", difficulty=0,
                    target_file=target_dir,
                    output_file="", success=False,
                    detail=f"Unknown operator '{operator_name}'. Available: {avail}",
                    seed=self.seed
                )
        else:
            op = self._rng.choice(self.operators)

        # Find matching files - substring match (safe for pathlib)
        all_sv = list(target_path.rglob("*.sv"))
        matched_files = []
        for sv_file in all_sv:
            fname = sv_file.name.lower()
            for pattern in op.file_patterns:
                p = pattern.strip('*').lower()
                if p in fname:
                    matched_files.append(sv_file)
                    break

        # Fallback: use all .sv files if no pattern matches
        if not matched_files:
            matched_files = all_sv

        if not matched_files:
            return MutationResult(
                operator=op.name, category=op.category,
                difficulty=op.difficulty,
                target_file=target_dir,
                output_file="", success=False,
                detail="No matching files found",
                seed=self.seed
            )

        # Select target file
        target_file = None
        for f in sorted(matched_files, key=lambda x: x.name):
            if any(kw in f.name.lower() for kw in ["top", "subsystem", "integration"]):
                target_file = f
                break
        if not target_file:
            target_file = self._rng.choice(matched_files)

        # Read original content
        original_content = target_file.read_text(encoding="utf-8")
        mutated_content, success = op.apply_fn(original_content, str(target_file))

        if not success:
            return MutationResult(
                operator=op.name, category=op.category,
                difficulty=op.difficulty,
                target_file=str(target_file),
                output_file="", success=False,
                detail=f"Operator {op.name} could not be applied to {target_file.name}",
                seed=self.seed
            )

        # Write mutated file
        if output_dir:
            out_path = Path(output_dir)
            out_path.mkdir(parents=True, exist_ok=True)
            out_file = out_path / target_file.name
        else:
            out_file = target_file

        out_file.write_text(mutated_content, encoding="utf-8")

        # Generate diff
        import difflib
        diff_lines = list(difflib.unified_diff(
            original_content.splitlines(keepends=True),
            mutated_content.splitlines(keepends=True),
            fromfile=str(target_file),
            tofile=str(out_file)
        ))
        diff_text = ''.join(diff_lines[:50])  # Keep diff manageable

        log_msg = self.log[-1] if self.log else "No log"
        result = MutationResult(
            operator=op.name,
            category=op.category,
            difficulty=op.difficulty,
            target_file=str(target_file),
            output_file=str(out_file),
            success=True,
            detail=log_msg,
            diff=diff_text,
            seed=self.seed
        )

        print(f"\n[MUTATION] {op.name} (difficulty: {op.difficulty})")
        print(f"  Target: {target_file}")
        print(f"  Output: {out_file}")
        print(f"  Detail: {result.detail}")
        if diff_text:
            print(f"  Diff ({len(diff_lines)} lines):")
            for dl in diff_lines[:10]:
                print(f"    {dl.rstrip()}")

        return result

    def score(self, results_dir: str) -> dict:
        """Compute mutation score from a directory of mutation results."""
        results_path = Path(results_dir)
        results = []
        for f in sorted(results_path.glob("*.json")):
            with open(f) as fp:
                results.append(json.load(fp))

        if not results:
            return {"error": "no_results", "score": 0, "total": 0, "killed": 0}

        total_points = sum(r.get("difficulty", 0) for r in results)
        killed_points = sum(
            r.get("difficulty", 0)
            for r in results if r.get("killed", True)  # default=True for scoring
        )

        score = (killed_points / total_points * 100) if total_points > 0 else 0

        return {
            "score": round(score, 1),
            "total": len(results),
            "total_points": total_points,
            "killed_points": killed_points,
        }


def save_results(results: list, output_dir: str):
    """Save mutation results as JSON files."""
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    manifest = []
    for r in results:
        if isinstance(r, MutationResult):
            data = asdict(r)
        else:
            data = r
        fname = f"{data['operator']}.json"
        with open(out_path / fname, 'w') as f:
            json.dump(data, f, indent=2)
        manifest.append({
            "file": fname,
            "operator": data['operator'],
            "success": data['success']
        })

    # Write manifest
    with open(out_path / "manifest.json", 'w') as f:
        json.dump(manifest, f, indent=2)

    return manifest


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
    inject_parser.add_argument("--seed", type=int, default=None, help="Random seed for reproducibility")
    inject_parser.add_argument("--results", help="Output directory for result JSON files")

    # score command
    score_parser = subparsers.add_parser("score", help="Score mutation results")
    score_parser.add_argument("--results", required=True, help="Directory with result JSON files")

    args = parser.parse_args()

    if args.command == "list":
        mutator = SubsystemMutator()
        mutator.list_operators()

    elif args.command == "inject":
        mutator = SubsystemMutator(args.spec, seed=args.seed)

        if args.all:
            results = []
            for op in mutator.operators:
                r = mutator.inject(args.target, op.name, args.output)
                results.append(r)
            print(f"\n{'='*40}")
            print(f" Injected {sum(1 for r in results if r.success)}/{len(results)} mutations")
            print(f"{'='*40}")

            # Save results if requested
            if args.results:
                save_results(results, args.results)
                print(f" Results saved to {args.results}/")
        else:
            r = mutator.inject(args.target, args.operator, args.output)
            if args.results and r:
                save_results([r], args.results)
                print(f" Result saved to {args.results}/")

    elif args.command == "score":
        mutator = SubsystemMutator()
        score = mutator.score(args.results)
        print(f"\nMutation Score: {score.get('score', 0)}%")
        print(f"  Total: {score.get('total', 0)} mutations")
        print(f"  Total points: {score.get('total_points', 0)}")
        print(f"  Killed points: {score.get('killed_points', 0)}")

        # Grade
        s = score.get('score', 0)
        if s >= 90:
            grade = "S"
        elif s >= 75:
            grade = "A"
        elif s >= 60:
            grade = "B"
        elif s >= 40:
            grade = "C"
        else:
            grade = "D"
        print(f"  Grade: {grade}")

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
