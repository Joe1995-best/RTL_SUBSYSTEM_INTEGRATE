//******************************************************************************
// APB Crossbar (Bus Matrix) - iverilog Compatible
//******************************************************************************
// Multi-master, multi-slave APB interconnect with address decode.
// Supports PREADY back-pressure and PSLVERR for unmapped regions.
//******************************************************************************
// NOTE: Simplified for iverilog - uses flat signal naming instead of packed arrays
//******************************************************************************

`timescale 1ns/1ps

module apb_crossbar (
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

  // Slave 0 interface (I2C Controller) - 0x4000_0000
  output wire                     s0_psel,
  output wire                     s0_penable,
  output wire                     s0_pwrite,
  output wire [31:0]              s0_paddr,
  output wire [31:0]              s0_pwdata,
  input  wire [31:0]              s0_prdata,
  input  wire                     s0_pready,
  input  wire                     s0_pslverr,

  // Slave 1 interface (OT DMA) - 0x4001_0000
  output wire                     s1_psel,
  output wire                     s1_penable,
  output wire                     s1_pwrite,
  output wire [31:0]              s1_paddr,
  output wire [31:0]              s1_pwdata,
  input  wire [31:0]              s1_prdata,
  input  wire                     s1_pready,
  input  wire                     s1_pslverr,

  // Slave 2 interface (GPIO) - 0x4002_0000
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
  // Address Decode
  //**************************************************************************
  wire sel0 = m0_psel && (m0_paddr[31:16] == 16'h4000);  // 0x4000_xxxx
  wire sel1 = m0_psel && (m0_paddr[31:16] == 16'h4001);  // 0x4001_xxxx
  wire sel2 = m0_psel && (m0_paddr[31:16] == 16'h4002);  // 0x4002_xxxx
  wire slave_valid = sel0 || sel1 || sel2;
  wire slave_error = m0_psel && !slave_valid;

  //**************************************************************************
  // Master -> Slave routing
  //**************************************************************************
  assign s0_psel    = sel0;
  assign s0_penable = m0_penable & sel0;
  assign s0_pwrite  = m0_pwrite  & sel0;
  assign s0_paddr   = m0_paddr;
  assign s0_pwdata  = m0_pwdata;

  assign s1_psel    = sel1;
  assign s1_penable = m0_penable & sel1;
  assign s1_pwrite  = m0_pwrite  & sel1;
  assign s1_paddr   = m0_paddr;
  assign s1_pwdata  = m0_pwdata;

  assign s2_psel    = sel2;
  assign s2_penable = m0_penable & sel2;
  assign s2_pwrite  = m0_pwrite  & sel2;
  assign s2_paddr   = m0_paddr;
  assign s2_pwdata  = m0_pwdata;

  //**************************************************************************
  // Slave -> Master response mux
  //**************************************************************************
  reg [31:0] resp_prdata;
  reg        resp_pready;
  reg        resp_pslverr;

  always @(*) begin
    if (slave_error) begin
      resp_prdata  = 32'h0;
      resp_pready  = 1'b1;
      resp_pslverr = 1'b1;
    end else if (sel0) begin
      resp_prdata  = s0_prdata;
      resp_pready  = s0_pready;
      resp_pslverr = s0_pslverr;
    end else if (sel1) begin
      resp_prdata  = s1_prdata;
      resp_pready  = s1_pready;
      resp_pslverr = s1_pslverr;
    end else if (sel2) begin
      resp_prdata  = s2_prdata;
      resp_pready  = s2_pready;
      resp_pslverr = s2_pslverr;
    end else begin
      resp_prdata  = 32'h0;
      resp_pready  = 1'b1;
      resp_pslverr = 1'b0;
    end
  end

  assign m0_prdata  = resp_prdata;
  assign m0_pready  = resp_pready;
  assign m0_pslverr = resp_pslverr;

endmodule
