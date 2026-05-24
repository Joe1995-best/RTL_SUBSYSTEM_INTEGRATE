//******************************************************************************
// APB Crossbar (Bus Matrix) — Parameterized
//******************************************************************************
// Multi-master, multi-slave APB interconnect with parameterized address decode.
// Uses generate loops for scalable slave expansion.
// Supports PREADY back-pressure and PSLVERR for unmapped regions.
//
// Address decoding uses BASE + MASK per slave for precise range matching,
// removing the old hardcoded 64KB granularity.
//******************************************************************************

`timescale 1ns/1ps

module apb_crossbar #(
  parameter NUM_SLAVES = 3,
  // Packed parameter arrays for slave address configuration
  // Format: { slave[N-1]_addr, ... , slave[0]_addr }
  parameter [32*NUM_SLAVES-1:0] SLAVE_ADDRS = {
    32'h4002_0000,                                 // Slave 2: GPIO base
    32'h4001_0000,                                 // Slave 1: DMA base
    32'h4000_0000                                  // Slave 0: I2C base
  },
  // Mask: 1 = compare this bit, 0 = ignore this bit
  // Default masks allow 64KB per slave (FFFF_0000)
  parameter [32*NUM_SLAVES-1:0] SLAVE_MASKS = {
    32'hFFFF_0000,
    32'hFFFF_0000,
    32'hFFFF_0000
  },
  // Per-slave ready signals: 0=sync (registered), 1=async (combinational)
  parameter [NUM_SLAVES-1:0] SLAVE_ASYNC_READY = 3'b111
)(
  input  wire                     clk,
  input  wire                     rstn,

  // Master 0 interface (CPU)
  input  wire                     m0_psel,
  input  wire                     m0_penable,
  input  wire                     m0_pwrite,
  input  wire [31:0]              m0_paddr,
  input  wire [31:0]              m0_pwdata,
  output wire [31:0]              m0_prdata,
  output wire                     m0_pready,
  output wire                     m0_pslverr,

  // Slave 0 interface (I2C Controller) — 0x4000_0000
  output wire                     s0_psel,
  output wire                     s0_penable,
  output wire                     s0_pwrite,
  output wire [31:0]              s0_paddr,
  output wire [31:0]              s0_pwdata,
  input  wire [31:0]              s0_prdata,
  input  wire                     s0_pready,
  input  wire                     s0_pslverr,

  // Slave 1 interface (OT DMA) — 0x4001_0000
  output wire                     s1_psel,
  output wire                     s1_penable,
  output wire                     s1_pwrite,
  output wire [31:0]              s1_paddr,
  output wire [31:0]              s1_pwdata,
  input  wire [31:0]              s1_prdata,
  input  wire                     s1_pready,
  input  wire                     s1_pslverr,

  // Slave 2 interface (GPIO) — 0x4002_0000
  output wire                     s2_psel,
  output wire                     s2_penable,
  output wire                     s2_pwrite,
  output wire [31:0]              s2_paddr,
  output wire [31:0]              s2_pwdata,
  input  wire [31:0]              s2_prdata,
  input  wire                     s2_pready,
  input  wire                     s2_pslverr
);

  //**************************************************************************
  // Address Decode — parameterized via generate
  // Uses (paddr & MASK) == BASE for precise range matching.
  //**************************************************************************
  wire [NUM_SLAVES-1:0] slave_sel;
  wire                   slave_error;
  genvar g;

  generate
    for (g = 0; g < NUM_SLAVES; g = g + 1) begin : gen_decode
      assign slave_sel[g] = m0_psel &&
        ((m0_paddr & SLAVE_MASKS[g*32 +: 32]) == SLAVE_ADDRS[g*32 +: 32]);
    end
  endgenerate

  assign slave_error = m0_psel && (slave_sel == 0);

`ifdef APB_XBAR_ONEHOT_CHECK
  // SVA: Only one slave selected
  property p_onehot_select;
    @(posedge clk) disable iff (!rstn)
    m0_psel |-> $onehot0(slave_sel);
  endproperty
  assert property (p_onehot_select)
    else $error("APB_XBAR: Multiple slaves selected for addr 0x%08h", m0_paddr);
`endif

  //**************************************************************************
  // Master -> Slave routing (combinational)
  //**************************************************************************
  wire [NUM_SLAVES-1:0] slave_routed_psel;
  wire [NUM_SLAVES-1:0] slave_routed_penable;
  wire [NUM_SLAVES-1:0] slave_routed_pwrite;
  wire [NUM_SLAVES-1:0] slave_routed_pready;
  wire [NUM_SLAVES-1:0] slave_routed_pslverr;

  generate
    for (g = 0; g < NUM_SLAVES; g = g + 1) begin : gen_routing
      assign slave_routed_psel[g]    = slave_sel[g] && m0_psel;
      assign slave_routed_penable[g] = m0_penable && slave_routed_psel[g];
      assign slave_routed_pwrite[g]  = m0_pwrite  && slave_routed_psel[g];
    end
  endgenerate

  //**************************************************************************
  // Slave interface connections
  //**************************************************************************
  // Slave 0
  assign s0_psel    = (NUM_SLAVES > 0) ? slave_routed_psel[0]    : 1'b0;
  assign s0_penable = (NUM_SLAVES > 0) ? slave_routed_penable[0] : 1'b0;
  assign s0_pwrite  = (NUM_SLAVES > 0) ? slave_routed_pwrite[0]  : 1'b0;
  assign s0_paddr   = (NUM_SLAVES > 0) ? m0_paddr : 32'h0;
  assign s0_pwdata  = (NUM_SLAVES > 0) ? m0_pwdata : 32'h0;

  // Slave 1
  assign s1_psel    = (NUM_SLAVES > 1) ? slave_routed_psel[1]    : 1'b0;
  assign s1_penable = (NUM_SLAVES > 1) ? slave_routed_penable[1] : 1'b0;
  assign s1_pwrite  = (NUM_SLAVES > 1) ? slave_routed_pwrite[1]  : 1'b0;
  assign s1_paddr   = (NUM_SLAVES > 1) ? m0_paddr : 32'h0;
  assign s1_pwdata  = (NUM_SLAVES > 1) ? m0_pwdata : 32'h0;

  // Slave 2
  assign s2_psel    = (NUM_SLAVES > 2) ? slave_routed_psel[2]    : 1'b0;
  assign s2_penable = (NUM_SLAVES > 2) ? slave_routed_penable[2] : 1'b0;
  assign s2_pwrite  = (NUM_SLAVES > 2) ? slave_routed_pwrite[2]  : 1'b0;
  assign s2_paddr   = (NUM_SLAVES > 2) ? m0_paddr : 32'h0;
  assign s2_pwdata  = (NUM_SLAVES > 2) ? m0_pwdata : 32'h0;

  //**************************************************************************
  // Slave -> Master response mux
  //**************************************************************************
  reg [31:0] resp_prdata;
  reg        resp_pready;
  reg        resp_pslverr;

  integer i;
  always @(*) begin
    resp_prdata  = 32'h0;
    resp_pready  = 1'b1;
    resp_pslverr = 1'b0;

    if (slave_error) begin
      resp_prdata  = 32'h0;
      resp_pready  = 1'b1;
      resp_pslverr = 1'b1;
    end else begin
      for (i = 0; i < NUM_SLAVES; i = i + 1) begin
        if (slave_sel[i]) begin
          resp_prdata  = (i == 0) ? s0_prdata :
                         (i == 1) ? s1_prdata : s2_prdata;
          resp_pready  = (i == 0) ? s0_pready :
                         (i == 1) ? s1_pready : s2_pready;
          resp_pslverr = (i == 0) ? s0_pslverr :
                         (i == 1) ? s1_pslverr : s2_pslverr;
        end
      end
    end
  end

  assign m0_prdata  = resp_prdata;
  assign m0_pready  = resp_pready;
  assign m0_pslverr = resp_pslverr;

endmodule
