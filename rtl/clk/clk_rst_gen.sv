//******************************************************************************
// Clock Divider + Reset Synchronizer
//******************************************************************************
// Generates divided clocks and provides reset synchronization (async assert,
// sync deassert) per clock domain.
//******************************************************************************

`timescale 1ns/1ps

module clk_rst_gen #(
  parameter INPUT_FREQ_MHZ = 50,
  parameter CLK_DIVIDER    = 1    // 1 = passthrough
)(
  input  logic ext_clk,
  input  logic ext_rstn,

  output logic core_clk,
  output logic core_rstn
);

  //**************************************************************************
  // Clock divider: simple counter-based (for simulation only)
  //**************************************************************************
  generate
    if (CLK_DIVIDER == 1) begin : gen_passthrough
      assign core_clk = ext_clk;
    end else begin : gen_divider
      reg [15:0] cnt;
      reg div_clk;

      always @(posedge ext_clk or negedge ext_rstn) begin
        if (!ext_rstn) begin
          cnt <= 16'h0;
        end else begin
          cnt <= cnt + 16'h1;
          if (cnt >= CLK_DIVIDER - 1)
            cnt <= 16'h0;
        end
      end

      assign div_clk = (cnt < (CLK_DIVIDER / 2));
      assign core_clk = div_clk;
    end
  endgenerate

  //**************************************************************************
  // Reset synchronizer: async assert, sync deassert (2-FF)
  //**************************************************************************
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
