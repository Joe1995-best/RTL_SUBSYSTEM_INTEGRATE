#!/usr/bin/env python3
"""
Unit tests for the subsystem mutation engine.
Tests each operator to verify:
  - Line-based precision (no regex replace ambiguity)
  - Correct mutation application
  - Graceful failure when pattern not found
"""

import sys
import os
import tempfile
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from engines.subsystem_mutator import SubsystemMutator, MutationResult


# ============================================================================
# Test fixtures — minimal SV snippets for each operator
# ============================================================================

SS_BUS_SOURCE = """\
module apb_crossbar #(
  parameter NUM_SLAVES = 3,
  parameter [32*NUM_SLAVES-1:0] SLAVE_ADDRS = {
    32'h4002_0000, // Slave 2: GPIO
    32'h4001_0000, // Slave 1: DMA
    32'h4000_0000  // Slave 0: I2C
  },
  parameter [32*NUM_SLAVES-1:0] SLAVE_MASKS = {
    32'hFFFF_0000,
    32'hFFFF_0000,
    32'hFFFF_0000
  }
)(
  input wire clk
);
endmodule
"""

SS_BUS_DUPLICATE_SOURCE = """\
module apb_crossbar #(
  parameter NUM_SLAVES = 3,
  parameter [32*NUM_SLAVES-1:0] SLAVE_ADDRS = {
    32'h4000_0000, // Slave 0 (dup value!)
    32'h4001_0000, // Slave 1
    32'h4000_0000  // Slave 2 (dup value!)
  }
)(
  input wire clk
);
endmodule
"""

SS_BASE_SOURCE = """\
module addr_decoder #(
  parameter logic [31:0] SLAVE_BASES [3] = '{
    32'h4000_0000,
    32'h4001_0000,
    32'h4002_0000
  },
  parameter logic [31:0] SLAVE_SIZES [3] = '{
    32'h0000_1000,
    32'h0000_2000,
    32'h0000_1000
  }
)(
  input wire psel
);
  wire sel0 = (psel && (paddr[31:16] == 16'h4000));
  wire sel1 = (psel && (paddr[31:16] == 16'h4001));
  wire sel2 = (psel && (paddr[31:16] == 16'h4002));
endmodule
"""

SS_IRQ_SOURCE = """\
module subsystem_top (
  input wire clk, rstn
);
  wire gpio_intr, i2c_intr_done, i2c_intr_err;
  wire dma_intr_done, dma_intr_chunk, dma_intr_err;

  assign irq_sources = {
    gpio_intr,       // [7]: gpio
    1'b0,            // [6]: reserved
    dma_intr_err,    // [5]: dma_error
    dma_intr_chunk,  // [4]: dma_chunk_done
    dma_intr_done,   // [3]: dma_done
    1'b0,            // [2]: reserved
    i2c_intr_err,    // [1]: i2c_error
    i2c_intr_done    // [0]: i2c_done
  };
endmodule
"""

SS_CLK_SOURCE = """\
module subsystem_top (
  input wire ext_clk, ext_rstn
);
  wire core_clk, core_rstn;
  clk_rst_gen u_clk (
    .clk  (core_clk),
    .rstn (core_rstn)
  );
  i2c_controller u_i2c (
    .clk  (core_clk),
    .rstn (core_rstn)
  );
endmodule
"""

SS_PARAM_SOURCE = """\
module subsystem_top (
  input wire clk
);
  i2c_controller #(
    .ADDR_WIDTH(12),
    .DATA_WIDTH(32)
  ) u_i2c (
    .clk(clk)
  );
  gpio_ctrl #(
    .NUM_PINS(8),
    .ADDR_WIDTH(12)
  ) u_gpio (
    .clk(clh)
  );
endmodule
"""

SS_COND_SOURCE = """\
module subsystem_top (
  input wire clk
);
  wire s0_psel, s1_psel, s2_psel;
  i2c_controller u_i2c (
    .psel(s0_psel)
  );
  ot_dma_core u_dma (
    .psel(s1_psel)
  );
  gpio_ctrl u_gpio (
    .psel(s2_psel)
  );
endmodule
"""

SS_RST_SOURCE = """\
subsystem:
  name: demo
  reset_tree:
    - name: core_rstn
      reset_order:
        - i2c_ctrl
        - dma_ctrl
        - gpio
"""

SS_DMA_SOURCE = """\
module ot_dma_core (
  input wire clk
);
  reg [31:0] src_addr_lo_q;
  reg [31:0] dst_addr_lo_q;
  assign host_addr_o = (state_q == 3'd1) ? src_addr_lo_q : dst_addr_lo_q;
endmodule
"""

SS_CDC_SOURCE = """\
module clk_rst_gen (
  input logic ext_clk, ext_rstn,
  output logic core_clk, core_rstn
);
  reg rstn_sync0, rstn_sync1;
  always @(posedge core_clk or negedge ext_rstn) begin
    if (!ext_rstn) begin
      rstn_sync0 <= 1'b0;
      rstn_sync1 <= 1'b0;
    end else begin
      rstn_sync0 <= 1'b1;
      rstn_sync1 <= rstn_sync0;
    end
  end
  assign core_rstn = rstn_sync1;
endmodule
"""


# ============================================================================
# Test helpers
# ============================================================================

def check_operator(name, source, expected_keywords, check_line_based=True):
    """Run a mutation operator and verify the result."""
    mutator = SubsystemMutator(seed=42)

    op = next((o for o in mutator.operators if o.name == name), None)
    assert op is not None, f"Operator {name} not found"

    mutated, success = op.apply_fn(source, f"test_{name}.sv")
    assert success, f"Operator {name} should succeed on valid source"

    for kw in expected_keywords:
        assert kw in mutated, f"Result should contain '{kw}' after {name} mutation"

    if check_line_based:
        # Verify the mutation actually changed SOMETHING
        assert mutated != source, f"Operator {name} should modify the source"

    return mutated


def check_no_match(name, source):
    """Verify an operator gracefully fails when pattern not found."""
    mutator = SubsystemMutator(seed=42)
    op = next((o for o in mutator.operators if o.name == name), None)
    assert op is not None

    mutated, success = op.apply_fn(source, "test_no_match.sv")
    assert not success, f"Operator {name} should fail on non-matching source"
    assert mutated == source, "Source should be unchanged on failure"


# ============================================================================
# Tests
# ============================================================================

def test_ss_bus():
    """SS-BUS: Swap two slave addresses using line-based approach."""
    result = check_operator("SS-BUS", SS_BUS_SOURCE, ["32'h4001_0000", "32'h4002_0000"])
    print("  PASS SS-BUS basic swap")


def test_ss_bus_duplicate_addresses():
    """
    SS-BUS: Line-based, so duplicate address values DON'T cause ambiguity.
    Two lines with the same 32'h4000_0000 value — each line is changed independently.
    """
    mutator = SubsystemMutator(seed=42)
    op = next(o for o in mutator.operators if o.name == "SS-BUS")

    mutated, success = op.apply_fn(SS_BUS_DUPLICATE_SOURCE, "test_dup.sv")
    assert success, "SS-BUS should handle duplicate address values"
    # With 3 entries, swapping first two should change something
    assert mutated != SS_BUS_DUPLICATE_SOURCE, "Should modify source"
    print("  PASS SS-BUS duplicate addresses (line-based -> no ambiguity)")


def test_ss_base():
    """SS-BASE: Shift an address by offset — line-based precision."""
    result = check_operator("SS-BASE", SS_BASE_SOURCE, ["32'h"])
    # Verify the source changed but lines are still intact
    lines_before = SS_BASE_SOURCE.split('\n')
    lines_after = result.split('\n')
    assert len(lines_before) == len(lines_after), "Should preserve line count"
    print("  PASS SS-BASE line-based address offset")


def test_ss_irq():
    """SS-IRQ: Swap two IRQ source lines."""
    result = check_operator("SS-IRQ", SS_IRQ_SOURCE, ["gpio_intr", "irq_sources"])

    # Verify swap happened: the original order should be different
    orig_lines = SS_IRQ_SOURCE.split('\n')
    mut_lines = result.split('\n')
    # Count changes (should be 2 lines swapped)
    changes = sum(1 for a, b in zip(orig_lines, mut_lines) if a != b)
    assert changes >= 2, f"Expected >= 2 line changes, got {changes}"
    print(f"  PASS SS-IRQ line swap ({changes} lines changed)")


def test_ss_clk():
    """SS-CLK: Replace core_clk with ext_clk."""
    result = check_operator("SS-CLK", SS_CLK_SOURCE, ["ext_clk"])
    assert "core_clk" in result, "Unchanged .clk() should still have core_clk"
    print("  PASS SS-CLK clock misassignment")


def test_ss_param():
    """SS-PARAM: Change a parameter value."""
    result = check_operator("SS-PARAM", SS_PARAM_SOURCE, ["ADDR_WIDTH", "DATA_WIDTH"])

    # Verify at least one parameter value changed
    changes = sum(1 for a, b in zip(SS_PARAM_SOURCE.split('\n'), result.split('\n')) if a != b)
    assert changes > 0, f"Expected >= 1 line changes, got {changes}"
    print("  PASS SS-PARAM parameter corruption")


def test_ss_conn():
    """SS-CONN: Swap two port connections."""
    result = check_operator("SS-CONN", SS_COND_SOURCE, ["s0_psel", "s1_psel"])
    # After swap, .psel(s0_psel) should have moved to u_dma
    print("  PASS SS-CONN port cross-connection")


def test_ss_cdc():
    """SS-CDC: Comment out a CDC sync stage."""
    result = check_operator("SS-CDC", SS_CDC_SOURCE, ["CDC mutation"])
    print("  PASS SS-CDC synchronizer removal")


def test_ss_rst():
    """SS-RST: Reverse reset release order."""
    result = check_operator("SS-RST", SS_RST_SOURCE, ["reset_order"], check_line_based=False)
    print("  PASS SS-RST reset order inversion")


def test_ss_dma():
    """SS-DMA: Swap DMA src/dst addresses."""
    result = check_operator("SS-DMA", SS_DMA_SOURCE, ["host_addr_o"])
    print("  PASS SS-DMA channel crossover")


# ============================================================================
# Negative tests (graceful failure)
# ============================================================================

def test_no_match_ss_bus():
    check_no_match("SS-BUS", "module not_a_crossbar; endmodule")
    print("  PASS SS-BUS no-match graceful failure")


def test_no_match_ss_base():
    check_no_match("SS-BASE", "module no_addresses; endmodule")
    print("  PASS SS-BASE no-match graceful failure")


def test_no_match_ss_irq():
    check_no_match("SS-IRQ", "module no_irq; endmodule")
    print("  PASS SS-IRQ no-match graceful failure")


def test_mutation_result_structure():
    """MutationResult should have the right fields."""
    r = MutationResult(
        operator="SS-BASE", category="address_map",
        difficulty=94, target_file="test.sv",
        output_file="test_out.sv", success=True,
        detail="Test mutation", seed=42
    )
    assert r.success
    assert r.operator == "SS-BASE"
    assert r.difficulty == 94
    assert r.seed == 42
    print("  PASS MutationResult structure")


def test_seed_reproducibility():
    """Same seed should produce same mutation."""
    mut1 = SubsystemMutator(seed=12345)
    mut2 = SubsystemMutator(seed=12345)

    op1 = next(o for o in mut1.operators if o.name == "SS-PARAM")
    op2 = next(o for o in mut2.operators if o.name == "SS-PARAM")

    r1, _ = op1.apply_fn(SS_PARAM_SOURCE, "test.sv")
    r2, _ = op2.apply_fn(SS_PARAM_SOURCE, "test.sv")

    assert r1 == r2, "Same seed should produce identical mutations"
    print("  PASS seed reproducibility")


# ============================================================================
# Main
# ============================================================================

def main():
    tests = [
        ("SS-BUS basic swap", test_ss_bus),
        ("SS-BUS duplicate addrs", test_ss_bus_duplicate_addresses),
        ("SS-BASE line-based", test_ss_base),
        ("SS-IRQ line swap", test_ss_irq),
        ("SS-CLK misassignment", test_ss_clk),
        ("SS-PARAM corruption", test_ss_param),
        ("SS-CONN cross-connect", test_ss_conn),
        ("SS-CDC sync removal", test_ss_cdc),
        ("SS-RST order reversal", test_ss_rst),
        ("SS-DMA channel swap", test_ss_dma),
        ("SS-BUS no-match", test_no_match_ss_bus),
        ("SS-BASE no-match", test_no_match_ss_base),
        ("SS-IRQ no-match", test_no_match_ss_irq),
        ("MutationResult struct", test_mutation_result_structure),
        ("Seed reproducibility", test_seed_reproducibility),
    ]

    passed = 0
    failed = 0

    print(f"\n{'='*60}")
    print(f" Subsystem Mutation Engine — Unit Tests")
    print(f"{'='*60}\n")

    for name, test_fn in tests:
        try:
            test_fn()
            passed += 1
        except Exception as e:
            print(f"  FAIL {name}: {e}")
            import traceback
            traceback.print_exc()
            failed += 1

    print(f"\n{'='*60}")
    print(f" Results: {passed} passed, {failed} failed")
    if failed > 0:
        print(f" *** {failed} TESTS FAILED ***")
    print(f"{'='*60}\n")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
