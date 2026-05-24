// Copyright lowRISC contributors (OpenTitan project).
// Licensed under the Apache License, Version 2.0, see LICENSE for details.
// SPDX-License-Identifier: Apache-2.0

// Simplified DMA core module ? APB control interface adaptation
// Original: hw/ip/dma/rtl/dma.sv from lowRISC/opentitan

module ot_dma_core (
  input  wire        clk_i,
  input  wire        rst_ni,
  // APB control interface
  input  wire        psel,
  input  wire        penable,
  input  wire        pwrite,
  input  wire [15:0] paddr,
  input  wire [31:0] pwdata,
  output  [31:0] prdata,
  output         pready,
  output         pslverr,
  // DMA interrupts
  output         intr_dma_done_o,
  output         intr_dma_chunk_done_o,
  output         intr_dma_error_o,
  // Host TL-UL port (to OT internal bus)
  output  [31:0] host_addr_o,
  output         host_req_o,
  output         host_we_o,
  output  [31:0] host_wdata_o,
  input  wire        host_gnt_i,
  input  wire [31:0] host_rdata_i,
  input  wire        host_rvalid_i,
  input  wire        host_err_i
);

  reg [31:0] prdata_r;
  assign prdata = prdata_r;

  // DMA registers
  reg [31:0] src_addr_lo_q,  src_addr_hi_q;
  reg [31:0] dst_addr_lo_q,  dst_addr_hi_q;
  reg [3:0]  src_asid_q,     dst_asid_q;
  reg [31:0] total_data_size_q;
  reg [31:0] chunk_data_size_q;
  reg [2:0]  transfer_width_q;
  reg        enable_q, start_q, stop_q;
  reg        busy_q, active_q, error_flag_q, done_q;
  reg [3:0]  error_code_q;
  reg        dma_done_intr_q, dma_chunk_intr_q, dma_error_intr_q;
  reg        en_dma_done_q, en_chunk_q, en_error_q;
  reg        src_incr_en_q, dst_incr_en_q;
  reg [11:0] src_incr_val_q, dst_incr_val_q;

  // Register address decode
  reg [15:0] reg_addr;
  reg        reg_write;
  reg        reg_read;
  reg        reg_active;
  // pslverr: forward declaration
  wire       pslverr_in;

  assign reg_addr  = paddr;
  assign reg_write = psel && penable && pwrite;
  assign reg_read  = psel && penable && !pwrite;
  assign reg_active = psel && penable;

  assign pready = 1'b1;

  // APB read
  always @(*) begin
    prdata_r = 0;
    if (reg_read) begin
      case (reg_addr)
        16'h0000: prdata_r = src_addr_lo_q;
        16'h0004: prdata_r = src_addr_hi_q;
        16'h0008: prdata_r = dst_addr_lo_q;
        16'h000C: prdata_r = dst_addr_hi_q;
        16'h0010: prdata_r = {28'h0, dst_asid_q, src_asid_q};
        16'h0028: prdata_r = total_data_size_q;
        16'h002C: prdata_r = chunk_data_size_q;
        16'h0030: prdata_r = {29'h0, transfer_width_q};
        16'h0034: prdata_r = {28'h0, enable_q, stop_q, start_q};
        16'h0038: prdata_r = {27'h0, done_q, error_flag_q, active_q, busy_q};
        16'h003C: prdata_r = error_code_q;
        16'h0040: prdata_r = {29'h0, dma_error_intr_q, dma_chunk_intr_q, dma_done_intr_q};
        16'h0044: prdata_r = {29'h0, en_error_q, en_chunk_q, en_dma_done_q};
        16'h004C: prdata_r = {4'h0, dst_incr_val_q, 4'h0, src_incr_val_q,
                           src_incr_en_q, dst_incr_en_q};
        default: prdata_r = 0;
      endcase
    end
  end

  // APB write
  always @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      src_addr_lo_q     <= 0;
      src_addr_hi_q     <= 0;
      dst_addr_lo_q     <= 0;
      dst_addr_hi_q     <= 0;
      src_asid_q        <= 4'h7;
      dst_asid_q        <= 4'h7;
      total_data_size_q <= 0;
      chunk_data_size_q <= 0;
      transfer_width_q  <= 0;
      enable_q          <= 0;
      start_q           <= 0;
      stop_q            <= 0;
      dma_done_intr_q   <= 0;
      dma_chunk_intr_q  <= 0;
      dma_error_intr_q  <= 0;
      en_dma_done_q     <= 0;
      en_chunk_q        <= 0;
      en_error_q        <= 0;
      src_incr_en_q     <= 0;
      dst_incr_en_q     <= 0;
      src_incr_val_q    <= 0;
      dst_incr_val_q    <= 0;
    end else if (reg_write) begin
      case (reg_addr)
        16'h0000: src_addr_lo_q <= pwdata;
        16'h0004: src_addr_hi_q <= pwdata;
        16'h0008: dst_addr_lo_q <= pwdata;
        16'h000C: dst_addr_hi_q <= pwdata;
        16'h0010: begin src_asid_q <= pwdata[3:0]; dst_asid_q <= pwdata[7:4]; end
        16'h0028: total_data_size_q <= pwdata;
        16'h002C: chunk_data_size_q <= pwdata;
        16'h0030: transfer_width_q  <= pwdata[2:0];
        16'h0034: begin enable_q <= pwdata[2]; start_q <= pwdata[0]; stop_q <= pwdata[1]; end
        16'h0040: begin
          if (pwdata[0]) dma_done_intr_q  <= 1'b0;
          if (pwdata[1]) dma_chunk_intr_q <= 1'b0;
          if (pwdata[2]) dma_error_intr_q <= 1'b0;
        end
        16'h0044: begin en_dma_done_q <= pwdata[0]; en_chunk_q <= pwdata[1]; en_error_q <= pwdata[2]; end
        16'h004C: begin
          src_incr_en_q  <= pwdata[0];
          dst_incr_en_q  <= pwdata[1];
          src_incr_val_q <= pwdata[15:4];
          dst_incr_val_q <= pwdata[27:16];
        end
      endcase
    end
  end

  // DMA state machine (localparam encoding)
  localparam DmaIdle     = 3'd0;
  localparam DmaRead     = 3'd1;
  localparam DmaSendRead = 3'd2;
  localparam DmaWaitRead = 3'd3;
  localparam DmaWrite    = 3'd4;
  localparam DmaSendWrite= 3'd5;
  localparam DmaWaitWrite= 3'd6;
  localparam DmaDone     = 3'd7;

  reg [2:0] state_q, state_d;  // was dma_state_e (iverilog compat)
  reg [31:0] read_buffer_q;
  reg [31:0] remaining_q;

  always @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      state_q       <= DmaIdle;
      read_buffer_q <= 0;
      remaining_q   <= 0;
      busy_q        <= 0;
      active_q      <= 0;
      error_flag_q  <= 0;
      done_q        <= 0;
      error_code_q  <= 0;
    end else begin
      state_q       <= state_d;
      read_buffer_q <= read_buffer_q;
      remaining_q   <= remaining_q;
      busy_q        <= (state_d != DmaIdle);
      active_q      <= (state_d == DmaRead || state_d == DmaWrite || state_d == DmaSendRead ||
                         state_d == DmaSendWrite || state_d == DmaWaitRead || state_d == DmaWaitWrite);
      error_flag_q  <= 1'b0;
      done_q        <= done_q;
      error_code_q  <= 4'h0;

      case (state_q)
        DmaIdle: begin
          // Initialize remaining when start fires (state_q is still DmaIdle)
          if (start_q && enable_q) begin
            remaining_q <= total_data_size_q;
          end
        end
        DmaRead: begin
          if (host_rvalid_i && !host_err_i) begin
            read_buffer_q <= host_rdata_i;
          end else if (host_err_i) begin
            error_flag_q <= 1'b1;
            error_code_q <= 4'h2;
          end
        end
        DmaWrite: begin
          if (host_rvalid_i && !host_err_i) begin
            remaining_q <= remaining_q - 1;
            if (remaining_q <= 1) done_q <= 1'b1;
          end
        end
      endcase
    end
  end

  // Next state reg — posedge-synchronous (works with iverilog 11)
  always @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      state_d = 3'd0;  // force default to DmaIdle
    end else begin
      case (state_q)
        3'd0: if (start_q && enable_q) state_d = 3'd1;
        3'd1: state_d = 3'd2;
        3'd2: if (host_gnt_i)          state_d = 3'd3;
        3'd3: if (host_rvalid_i)       state_d = 3'd4;
        3'd4: if (remaining_q <= 1)    state_d = 3'd7; else state_d = 3'd5;
        3'd5: if (host_gnt_i)          state_d = 3'd6;
        3'd6: if (host_rvalid_i)       state_d = 3'd1;
        3'd7:                          state_d = 3'd0;
      endcase
    end
  end

  // Host interface
  assign host_req_o   = (state_q == DmaSendRead) || (state_q == DmaSendWrite);
  assign host_we_o    = (state_q == DmaSendWrite);
  assign host_addr_o  = (state_q == DmaSendRead || state_q == DmaRead) ?
                          src_addr_lo_q : dst_addr_lo_q;
  assign host_wdata_o = read_buffer_q;

  // Interrupt generation
  assign intr_dma_done_o      = done_q && en_dma_done_q;
  assign intr_dma_chunk_done_o = dma_chunk_intr_q && en_chunk_q;
  assign intr_dma_error_o     = error_flag_q && en_error_q;

  assign pslverr_in = (reg_active && paddr >= 16'h0050);
  assign pslverr = pslverr_in;

endmodule
