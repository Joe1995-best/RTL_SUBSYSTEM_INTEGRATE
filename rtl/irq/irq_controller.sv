//******************************************************************************
// Interrupt Controller - iverilog Compatible
//******************************************************************************
// Collects interrupts from multiple IPs, arbitrates by priority,
// and presents a single IRQ + vector to the CPU.
//******************************************************************************

`timescale 1ns/1ps

module irq_controller (
  input  wire                     clk,
  input  wire                     rstn,

  // Source interrupt inputs (from IPs)
  input  wire [7:0]               irq_sources_i,     // 8 sources

  // Trigger type per source: 0=level_high, 1=level_low, 2=edge_rising, 3=edge_falling
  // Encoded as packed bits: 2 bits per source, sources[3:0] in trig_lo, sources[7:4] in trig_hi
  input  wire [15:0]              trigger_type_i,     // 16 bits = 8 x 2-bit triggers

  // Priority per source: 4 bits per source
  input  wire [31:0]              priority_i,         // 32 bits = 8 x 4-bit priorities

  // Enable per source
  input  wire [7:0]               enable_i,

  // CPU interface
  output wire                     irq_o,
  output wire [2:0]               irq_vector_o,
  input  wire                     irq_ack_i,

  // Status
  output wire [7:0]               pending_o,
  output wire [7:0]               active_o,
  input  wire [7:0]               clear_i,

  // Software interrupt
  input  wire                     sw_irq_en_i,
  input  wire [2:0]               sw_irq_id_i
);

  //**************************************************************************
  // Edge detection
  //**************************************************************************
  reg [7:0] irq_sources_d;
  reg [7:0] edge_rise, edge_fall;

  always @(posedge clk or negedge rstn) begin
    if (!rstn)
      irq_sources_d <= 8'h0;
    else
      irq_sources_d <= irq_sources_i;
  end

  assign edge_rise = irq_sources_i & ~irq_sources_d;
  assign edge_fall = ~irq_sources_i & irq_sources_d;

  //**************************************************************************
  // Pending register
  //**************************************************************************
  reg [7:0] pending_q;
  integer i;

  always @(posedge clk or negedge rstn) begin
    if (!rstn) begin
      pending_q <= 8'h0;
    end else begin
      for (i = 0; i < 8; i = i + 1) begin
        if (clear_i[i]) begin
          pending_q[i] <= 1'b0;
        end else if (irq_ack_i && active_q[i]) begin
          pending_q[i] <= 1'b0;
        end else begin
          case (trigger_type_i[i*2 +: 2])
            2'b00: pending_q[i] <= irq_sources_i[i] & enable_i[i];
            2'b01: pending_q[i] <= ~irq_sources_i[i] & enable_i[i];
            2'b10: pending_q[i] <= (pending_q[i] | edge_rise[i]) & enable_i[i];
            2'b11: pending_q[i] <= (pending_q[i] | edge_fall[i]) & enable_i[i];
            default: pending_q[i] <= pending_q[i];
          endcase
        end
      end
      // SW IRQ injection
      if (sw_irq_en_i) begin
        pending_q[sw_irq_id_i] <= 1'b1;
      end
    end
  end

  assign pending_o = pending_q;

  //**************************************************************************
  // Priority arbitration
  //**************************************************************************
  reg [2:0] best_id;
  reg [2:0] best_priority;
  reg       any_pending;

  integer j;
  always @(*) begin
    best_id = 3'd0;
    best_priority = 3'd7;
    any_pending = 1'b0;
    for (j = 0; j < 8; j = j + 1) begin
      if (pending_q[j] && !active_q[j]) begin
        any_pending = 1'b1;
        if (priority_i[j*4 +: 4] < {1'b0, best_priority}) begin
          best_id = j[2:0];
          best_priority = priority_i[j*4 +: 3];
        end
      end
    end
  end

  //**************************************************************************
  // Active tracking
  //**************************************************************************
  reg [7:0] active_q;

  integer k;
  always @(posedge clk or negedge rstn) begin
    if (!rstn) begin
      active_q <= 8'h0;
    end else begin
      if (irq_ack_i) begin
        active_q <= 8'h0;
        active_q[best_id] <= 1'b1;
      end
      for (k = 0; k < 8; k = k + 1) begin
        if (active_q[k] && !pending_q[k]) begin
          active_q[k] <= 1'b0;
        end
      end
    end
  end

  assign active_o = active_q;
  assign irq_o = any_pending;
  assign irq_vector_o = best_id;

endmodule
