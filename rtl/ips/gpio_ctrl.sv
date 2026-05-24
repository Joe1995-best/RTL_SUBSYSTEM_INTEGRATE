//******************************************************************************
// GPIO Controller (Simple APB Slave)
//******************************************************************************
// 8-bit General Purpose I/O with APB register interface.
// Provides data_in (read pins), data_out (drive pins), output_enable,
// and interrupt-on-change capability.
//******************************************************************************

`timescale 1ns/1ps

module gpio_ctrl #(
  parameter NUM_PINS = 8,
  parameter ADDR_WIDTH = 12,
  parameter DATA_WIDTH = 32
)(
  input  wire                  clk,
  input  wire                  rstn,

  // APB Slave interface
  input  wire                  psel,
  input  wire                  penable,
  input  wire                  pwrite,
  input  wire [ADDR_WIDTH-1:0] paddr,
  input  wire [DATA_WIDTH-1:0] pwdata,
  output  [DATA_WIDTH-1:0] prdata,
  output                   pready,
  output                   pslverr,

  // GPIO pads
  input  wire [NUM_PINS-1:0]   gpio_in,
  output  [NUM_PINS-1:0]   gpio_out,
  output  [NUM_PINS-1:0]   gpio_oe,    // output enable

  // Interrupt
  output                   intr_o
);

  reg [DATA_WIDTH-1:0] prdata_r;
  assign prdata = prdata_r;

  //**************************************************************************
  // Registers
  //**************************************************************************
  reg [NUM_PINS-1:0] data_in_q;
  reg [NUM_PINS-1:0] data_out_q;
  reg [NUM_PINS-1:0] output_en_q;
  reg [NUM_PINS-1:0] intr_enable_q;
  reg [NUM_PINS-1:0] intr_state_q;
  reg [NUM_PINS-1:0] prev_in_q;

  //**************************************************************************
  // GPIO pad connections
  //**************************************************************************
  assign gpio_out = data_out_q;
  assign gpio_oe  = output_en_q;

  // Sample input pins
  always @(posedge clk or negedge rstn) begin
    if (!rstn) begin
      data_in_q  <= 0;
      prev_in_q  <= 0;
    end else begin
      data_in_q  <= gpio_in;
      prev_in_q  <= data_in_q;
    end
  end

  //**************************************************************************
  // Interrupt-on-change detection
  //**************************************************************************
  reg [NUM_PINS-1:0] change_det;
  assign change_det = data_in_q ^ prev_in_q;

  always @(posedge clk or negedge rstn) begin
    if (!rstn) begin
      intr_state_q <= 0;
    end else begin
      // Set on change
      intr_state_q <= intr_state_q | (change_det & intr_enable_q);
      // Clear on APB write to intr_state register
      if (psel && penable && pwrite && paddr == 12'h010) begin
        intr_state_q <= intr_state_q & ~pwdata[NUM_PINS-1:0];
      end
    end
  end

  assign intr_o = |intr_state_q;

  //**************************************************************************
  // APB interface
  //**************************************************************************
  assign pready  = 1'b1;
  assign pslverr = 1'b0;

  always @(posedge clk or negedge rstn) begin
    if (!rstn) begin
      data_out_q   <= 0;
      output_en_q  <= 0;
      intr_enable_q <= 0;
    end else if (psel && penable && pwrite) begin
      case (paddr)
        12'h004: data_out_q   <= pwdata[NUM_PINS-1:0];
        12'h008: output_en_q  <= pwdata[NUM_PINS-1:0];
        12'h014: intr_enable_q <= pwdata[NUM_PINS-1:0];
        default: ;
      endcase
    end
  end

  always @(*) begin
    prdata_r = 0;
    if (psel && penable && !pwrite) begin
      case (paddr)
        12'h000: prdata_r = {{(DATA_WIDTH-NUM_PINS){1'b0}}, data_in_q};
        12'h004: prdata_r = {{(DATA_WIDTH-NUM_PINS){1'b0}}, data_out_q};
        12'h008: prdata_r = {{(DATA_WIDTH-NUM_PINS){1'b0}}, output_en_q};
        12'h010: prdata_r = {{(DATA_WIDTH-NUM_PINS){1'b0}}, intr_state_q};
        12'h014: prdata_r = {{(DATA_WIDTH-NUM_PINS){1'b0}}, intr_enable_q};
        default: prdata_r = 0;
      endcase
    end
  end

endmodule
