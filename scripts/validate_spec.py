#!/usr/bin/env python3
"""
Specification Validator for RTL_SUBSYSTEM_INTEGRATE.

Checks consistency of subsystem specification YAML files:
  - Address overlapping detection
  - Interrupt source conflict detection
  - Bus protocol consistency
  - Clock/reset domain completeness
  - Data path validity

Usage:
    python scripts/validate_spec.py schemas/subsystem/subsystem_spec_example.yml
    python scripts/validate_spec.py --all
"""

import sys
import os
from pathlib import Path
from typing import List, Dict, Tuple

try:
    import yaml
except ImportError:
    print("ERROR: pyyaml is required. Run: pip install pyyaml")
    sys.exit(1)


ROOT = Path(__file__).parent.parent


class SpecValidator:
    """Validate subsystem spec consistency."""

    def __init__(self, spec_path: str):
        self.spec_path = Path(spec_path)
        with open(self.spec_path) as f:
            self.spec = yaml.safe_load(f)

        self.errors: List[str] = []
        self.warnings: List[str] = []
        self.info: List[str] = []

    def validate_all(self) -> bool:
        """Run all validators."""
        self.validate_bus_slaves()
        self.validate_interrupts()
        self.validate_clock_domains()
        self.validate_reset_tree()
        self.validate_data_paths()
        self.validate_infrastructure()

        return len(self.errors) == 0

    def _err(self, msg: str):
        self.errors.append(f"ERROR: {msg}")

    def _warn(self, msg: str):
        self.warnings.append(f"WARNING: {msg}")

    def _info(self, msg: str):
        self.info.append(f"INFO: {msg}")

    # ----------------------------------------------------------------
    # Bus slave validation
    # ----------------------------------------------------------------
    def validate_bus_slaves(self):
        """Check address overlap and alignment."""
        bus = self.spec.get("bus", {})
        slaves = bus.get("slaves", [])

        if not slaves:
            self._warn("No bus slaves defined")
            return

        self._info(f"Found {len(slaves)} bus slaves")

        # Check overlaps
        ranges: List[Tuple[str, int, int]] = []
        for s in slaves:
            name = s.get("name", "?")
            base = s.get("base_addr", 0)
            size = s.get("size", 0)
            if isinstance(base, str):
                base = int(base, 16) if base.startswith("0x") else int(base)
            if isinstance(size, str):
                size = int(size, 16) if size.startswith("0x") else int(size)

            end = base + size
            ranges.append((name, base, end))

            # Check alignment to size
            if size > 0 and (base % size) != 0:
                self._warn(f"Slave '{name}' base 0x{base:X} not aligned to size 0x{size:X}")

            # Check addr_width if specified
            aw = s.get("addr_width")
            if aw and aw < 32:
                max_decode = 2 ** aw
                if size > max_decode:
                    self._err(
                        f"Slave '{name}' size 0x{size:X} exceeds addr_width "
                        f"{aw}-bit range (0x{max_decode:X})"
                    )

        # Check pairwise overlaps
        for i in range(len(ranges)):
            for j in range(i + 1, len(ranges)):
                na, ba, ea = ranges[i]
                nb, bb, eb = ranges[j]
                if ba < eb and bb < ea:
                    self._err(
                        f"Address overlap: '{na}' [0x{ba:X}-0x{ea:X}) "
                        f"overlaps with '{nb}' [0x{bb:X}-0x{eb:X})"
                    )

        # Check unmapped region gap between slaves
        sorted_ranges = sorted(ranges, key=lambda x: x[1])
        for i in range(len(sorted_ranges) - 1):
            gap = sorted_ranges[i+1][1] - sorted_ranges[i][2]
            if gap > 0:
                self._info(
                    f"Gap of 0x{gap:X} bytes between "
                    f"'{sorted_ranges[i][0]}' and '{sorted_ranges[i+1][0]}'"
                )

    # ----------------------------------------------------------------
    # Interrupt validation
    # ----------------------------------------------------------------
    def validate_interrupts(self):
        """Check interrupt source conflicts."""
        interrupts = self.spec.get("interrupts", {})
        controller = interrupts.get("controller", {})

        num_sources = controller.get("num_sources", 0)
        triggers = controller.get("trigger_types", [])

        self._info(f"IRQ controller: {num_sources} sources, vectored={controller.get('type')}")

        # Check trigger type count doesn't exceed num_sources
        if triggers and num_sources:
            if len(triggers) > num_sources:
                self._err(
                    f"Trigger type count ({len(triggers)}) exceeds "
                    f"num_sources ({num_sources})"
                )

        # Check for duplicate source IP + interrupt name
        seen = set()
        for t in triggers:
            key = f"{t.get('source_ip')}:{t.get('name')}"
            if key in seen:
                self._err(f"Duplicate interrupt source: {key}")
            seen.add(key)

        # Check trigger types are valid
        valid_triggers = {"level_high", "level_low", "edge_rising", "edge_falling"}
        for t in triggers:
            trig = t.get("trigger", "")
            if trig not in valid_triggers:
                self._err(
                    f"Invalid trigger type '{trig}' for {t.get('name')}. "
                    f"Valid: {valid_triggers}"
                )

    # ----------------------------------------------------------------
    # Clock domain validation
    # ----------------------------------------------------------------
    def validate_clock_domains(self):
        """Check clock domain completeness."""
        clock_domains = self.spec.get("clock_domains", [])

        if not clock_domains:
            self._warn("No clock domains defined")
            return

        # Get all slave IP names
        bus = self.spec.get("bus", {})
        slave_names = {s.get("name") for s in bus.get("slaves", [])}

        # Check each IP is assigned to at least one clock domain
        assigned_ips = set()
        for cd in clock_domains:
            for ip in cd.get("ips", []):
                assigned_ips.add(ip)

        unassigned = slave_names - assigned_ips
        if unassigned:
            self._warn(f"IPs not assigned to any clock domain: {unassigned}")

        # Check for domain conflicts (same IP in multiple domains)
        ip_domains: Dict[str, List[str]] = {}
        for cd in clock_domains:
            name = cd.get("name", "?")
            for ip in cd.get("ips", []):
                ip_domains.setdefault(ip, []).append(name)
        for ip, domains in ip_domains.items():
            if len(domains) > 1:
                self._warn(f"IP '{ip}' is in multiple clock domains: {domains}")

    # ----------------------------------------------------------------
    # Reset tree validation
    # ----------------------------------------------------------------
    def validate_reset_tree(self):
        """Check reset tree consistency."""
        reset_tree = self.spec.get("reset_tree", [])

        if not reset_tree:
            self._warn("No reset tree defined")
            return

        for rst in reset_tree:
            name = rst.get("name", "?")
            polarity = rst.get("polarity", "")
            domain = rst.get("domain", "")

            if polarity not in ("active_low", "active_high"):
                self._warn(f"Reset '{name}' has unusual polarity: {polarity}")

            # Check domain exists
            clock_domains = self.spec.get("clock_domains", [])
            domain_names = {cd.get("name") for cd in clock_domains}
            if domain and domain not in domain_names:
                self._warn(f"Reset '{name}' domain '{domain}' not in clock domains")

    # ----------------------------------------------------------------
    # Data path validation
    # ----------------------------------------------------------------
    def validate_data_paths(self):
        """Check data path references."""
        data_paths = self.spec.get("data_paths", [])
        if not data_paths:
            return

        bus = self.spec.get("bus", {})
        slave_names = {s.get("name") for s in bus.get("slaves", [])}

        for dp in data_paths:
            name = dp.get("name", "?")
            src_ip = dp.get("source", {}).get("ip", "")
            sink_ip = dp.get("sink", {}).get("ip", "")

            if src_ip and src_ip not in slave_names:
                self._warn(f"Data path '{name}': source IP '{src_ip}' not in slave list")
            if sink_ip and sink_ip not in slave_names:
                self._warn(f"Data path '{name}': sink IP '{sink_ip}' not in slave list")

            dp_type = dp.get("type", "")
            valid_types = {"apb_bridge", "stream", "shared_mem"}
            if dp_type not in valid_types:
                self._err(
                    f"Data path '{name}': unknown type '{dp_type}'. "
                    f"Valid: {valid_types}"
                )

    # ----------------------------------------------------------------
    # Infrastructure validation
    # ----------------------------------------------------------------
    def validate_infrastructure(self):
        """Check that referenced RTL files exist."""
        subsystem = self.spec.get("subsystem", {})
        infra = subsystem.get("infrastructure", [])

        if not infra:
            return

        for item in infra:
            module = item.get("module", "")
            dir_name = item.get("dir", "")
            fp = ROOT / "rtl" / dir_name / f"{module}.sv"
            if not fp.exists():
                self._warn(f"Infrastructure module '{module}' not found at {fp}")

    # ----------------------------------------------------------------
    # Report
    # ----------------------------------------------------------------
    def report(self):
        """Print validation report."""
        print(f"\n{'='*60}")
        print(f" Spec Validation: {self.spec_path.name}")
        print(f"{'='*60}")

        for msg in self.info:
            print(f"  {msg}")
        for msg in self.warnings:
            print(f"  {msg}")
        for msg in self.errors:
            print(f"  {msg}")

        print(f"\n  Summary: "
              f"{len(self.errors)} errors, "
              f"{len(self.warnings)} warnings, "
              f"{len(self.info)} info")

        if not self.errors:
            print(f"  *** SPEC VALID ***")
        else:
            print(f"  *** SPEC INVALID — fix errors above ***")

        return len(self.errors) == 0


def validate_all_specs() -> bool:
    """Validate all spec YAML files in the schemas directory."""
    schema_dir = ROOT / "schemas"
    all_ok = True

    for yml_file in sorted(schema_dir.rglob("*.yml")):
        # Skip subsystem spec (validated individually)
        if "subsystem_spec" in yml_file.name:
            continue
        # Validate bus/addr/clk/rst/irq specs for basic YAML correctness
        try:
            with open(yml_file) as f:
                yaml.safe_load(f)
            print(f"  OK: {yml_file.relative_to(schema_dir)}")
        except yaml.YAMLError as e:
            print(f"  FAIL: {yml_file.relative_to(schema_dir)} — {e}")
            all_ok = False

    return all_ok


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Subsystem spec validator")
    parser.add_argument("spec", nargs="?", help="Spec YAML file to validate")
    parser.add_argument("--all", action="store_true", help="Validate all spec files")

    args = parser.parse_args()

    if args.all:
        print("Validating all spec files...")
        all_ok = validate_all_specs()

        # Validate subsystem spec
        default_spec = ROOT / "schemas" / "subsystem" / "subsystem_spec_example.yml"
        if default_spec.exists():
            v = SpecValidator(str(default_spec))
            spec_ok = v.validate_all()
            v.report()
            all_ok = all_ok and spec_ok

        if not all_ok:
            sys.exit(1)

    elif args.spec:
        v = SpecValidator(args.spec)
        spec_ok = v.validate_all()
        v.report()
        if not spec_ok:
            sys.exit(1)
    else:
        print("Usage: validate_spec.py <spec.yml> or validate_spec.py --all")
        print(f"\nDefault spec: {ROOT / 'schemas' / 'subsystem' / 'subsystem_spec_example.yml'}")
        print("Run with --all to validate all schemas")
        sys.exit(1)


if __name__ == "__main__":
    main()
