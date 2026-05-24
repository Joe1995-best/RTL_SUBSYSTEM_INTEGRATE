//******************************************************************************
// APB Address Decoder with SVA Assertions
//******************************************************************************
// Standalone address decoder module with built-in SystemVerilog Assertions.
// Can be used independently or instantiated inside apb_crossbar.
//
// Generated from: schemas/addr/addr_map_example.yml
//******************************************************************************

`timescale 1ns/1ps

module addr_decoder #(
  parameter int unsigned ADDR_WIDTH = 32,
  parameter int unsigned NUM_SLAVES  = 3,
  parameter logic [ADDR_WIDTH-1:0] SLAVE_BASES [NUM_SLAVES] = '{
    32'h4000_0000,
    32'h4001_0000,
    32'h4002_0000
  },
  parameter logic [ADDR_WIDTH-1:0] SLAVE_SIZES [NUM_SLAVES] = '{
    32'h0000_1000,
    32'h0000_2000,
    32'h0000_1000
  }
)(
  input  logic                        clk,
  input  logic                        rstn,
  input  logic                        psel,
  input  logic [ADDR_WIDTH-1:0]       paddr,
  output logic [NUM_SLAVES-1:0]       slave_sel,
  output logic                        decode_error
);

  //**************************************************************************
  // Address decode logic
  //**************************************************************************
  always_comb begin : decode
    slave_sel   = 0;
    decode_error = 1'b0;

    if (psel) begin
      for (int i = 0; i < NUM_SLAVES; i++) begin
        if (paddr >= SLAVE_BASES[i] &&
            paddr <  SLAVE_BASES[i] + SLAVE_SIZES[i]) begin
          slave_sel[i] = 1'b1;
        end
      end
      // If no slave matched and psel is active, it's an error
      if (slave_sel == 0) begin
        decode_error = 1'b1;
      end
    end
  end

  //**************************************************************************
  // SVA: One-hot select (only one slave selected at a time)
  //**************************************************************************
  `define ADDR_DEC_SVA_ON  // guard for simulation-only

  `ifdef ADDR_DEC_SVA_ON
  property p_onehot_select;
    @(posedge clk) disable iff (!rstn)
    psel |-> $onehot0(slave_sel);
  endproperty
  assert property (p_onehot_select)
    else $error("ADDR_DEC: Multiple slaves selected for addr 0x%08h", paddr);

  //************************************************************************
  // SVA: Unmapped access detection
  //************************************************************************
  property p_no_decode_error;
    @(posedge clk) disable iff (!rstn)
    psel |-> !decode_error;
  endproperty
  assert property (p_no_decode_error)
    else $warning("ADDR_DEC: Unmapped APB access to addr 0x%08h", paddr);

  //************************************************************************
  // SVA: Each slave's address range coverage
  //************************************************************************
  for (genvar i = 0; i < NUM_SLAVES; i++) begin : gen_cov
    cover property (@(posedge clk) psel && slave_sel[i])
      $info("ADDR_DEC: Slave %0d accessed at addr 0x%08h", i, paddr);
  end
  `endif

endmodule
