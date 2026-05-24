//******************************************************************************
// Subsystem Top-Level Integration - iverilog Compatible
//******************************************************************************
// Integrates all IPs into a complete subsystem:
//   - CPU master -> APB Crossbar -> I2C Controller, OT DMA, GPIO
//   - IRQ Controller collects interrupts from all IPs -> CPU
//   - Clock & Reset generation
//******************************************************************************
// Architecture:
//
//   +-------+    APB    +------------------+    APB    +----------+
//   |  CPU  |=========>|  APB Crossbar    |=========>| I2C Ctrl |
//   |(Master)|          | (1M x 3S)        |          +----------+
//   +---+---+          |                  |          +----------+
//       |              |                  |=========>| OT DMA   |
//       |              |                  |          +----+-----+
//       |              |                  |          +----------+
//       |              +------------------+=========>| GPIO     |
//       |                                        +---+----------+
//       |                                        |
//   +---+---+     IRQ       +---------------+    |  interrupts
//   |  IRQ  |<-------------|  IRQ Ctrl     |<---+
//   | ACK   |==============| (8 sources)   |
//   +-------+  vector     +---------------+
//******************************************************************************

`timescale 1ns/1ps

module subsystem_top (
  // External clock and reset
  input  wire                     ext_clk,
  input  wire                     ext_rstn,

  // I2C bus pads
  inout  wire                     i2c_scl,
  inout  wire                     i2c_sda,

  // GPIO pads (8 pins)
  input  wire [7:0]               gpio_in,
  output wire [7:0]               gpio_out,
  output wire [7:0]               gpio_oe,

  // DMA host interface (external memory bus)
  output wire [31:0]              dma_host_addr_o,
  output wire                     dma_host_req_o,
  output wire                     dma_host_we_o,
  output wire [31:0]              dma_host_wdata_o,
  input  wire                     dma_host_gnt_i,
  input  wire [31:0]              dma_host_rdata_i,
  input  wire                     dma_host_rvalid_i,
  input  wire                     dma_host_err_i,

  // CPU interrupt interface
  output wire                     cpu_irq_o,
  output wire [2:0]               cpu_irq_vector_o,
  input  wire                     cpu_irq_ack_i,

  // Exposed APB master (for testbench direct drive)
  input  wire                     cpu_psel,
  input  wire                     cpu_penable,
  input  wire                     cpu_pwrite,
  input  wire [31:0]              cpu_paddr,
  input  wire [31:0]              cpu_pwdata,
  output wire [31:0]              cpu_prdata,
  output wire                     cpu_pready,
  output wire                     cpu_pslverr
);

  //**************************************************************************
  // Clock & Reset Generation
  //**************************************************************************
  wire core_clk, core_rstn;

  clk_rst_gen #(
    .CLK_DIVIDER(1)
  ) u_clk_rst (
    .ext_clk   (ext_clk),
    .ext_rstn  (ext_rstn),
    .core_clk  (core_clk),
    .core_rstn (core_rstn)
  );

  //**************************************************************************
  // APB Crossbar (1 master x 3 slaves)
  //**************************************************************************
  // Slave 0 interface wires (I2C)
  wire s0_psel, s0_penable, s0_pwrite, s0_pready, s0_pslverr;
  wire [31:0] s0_paddr, s0_pwdata, s0_prdata;

  // Slave 1 interface wires (DMA)
  wire s1_psel, s1_penable, s1_pwrite, s1_pready, s1_pslverr;
  wire [31:0] s1_paddr, s1_pwdata, s1_prdata;

  // Slave 2 interface wires (GPIO)
  wire s2_psel, s2_penable, s2_pwrite, s2_pready, s2_pslverr;
  wire [31:0] s2_paddr, s2_pwdata, s2_prdata;

  apb_crossbar u_apb_xbar (
    .clk       (core_clk),
    .rstn      (core_rstn),

    // Master 0: CPU
    .m0_psel   (cpu_psel),
    .m0_penable(cpu_penable),
    .m0_pwrite (cpu_pwrite),
    .m0_paddr  (cpu_paddr),
    .m0_pwdata (cpu_pwdata),
    .m0_prdata (cpu_prdata),
    .m0_pready (cpu_pready),
    .m0_pslverr(cpu_pslverr),

    // Slave 0: I2C Controller
    .s0_psel   (s0_psel),
    .s0_penable(s0_penable),
    .s0_pwrite (s0_pwrite),
    .s0_paddr  (s0_paddr),
    .s0_pwdata (s0_pwdata),
    .s0_prdata (s0_prdata),
    .s0_pready (s0_pready),
    .s0_pslverr(s0_pslverr),

    // Slave 1: OT DMA Controller
    .s1_psel   (s1_psel),
    .s1_penable(s1_penable),
    .s1_pwrite (s1_pwrite),
    .s1_paddr  (s1_paddr),
    .s1_pwdata (s1_pwdata),
    .s1_prdata (s1_prdata),
    .s1_pready (s1_pready),
    .s1_pslverr(s1_pslverr),

    // Slave 2: GPIO Controller
    .s2_psel   (s2_psel),
    .s2_penable(s2_penable),
    .s2_pwrite (s2_pwrite),
    .s2_paddr  (s2_paddr),
    .s2_pwdata (s2_pwdata),
    .s2_prdata (s2_prdata),
    .s2_pready (s2_pready),
    .s2_pslverr(s2_pslverr)
  );

  //**************************************************************************
  // Address truncation check (simulation only)
  // Verifies that high bits beyond addr_width are not erroneously non-zero.
  //**************************************************************************
`ifdef ADDR_TRUNC_CHECK
  // I2C: addr_width=12, so paddr[31:12] must be x or 0 when selected
  property p_i2c_addr_high_zero;
    @(posedge core_clk) disable iff (!core_rstn)
    s0_psel && s0_penable |-> (s0_paddr[31:12] == 0);
  endproperty
  assert property (p_i2c_addr_high_zero)
    else $error("I2C: High bits non-zero in paddr 0x%08h", s0_paddr);

  // DMA: addr_width=16, so paddr[31:16] must be x or 0 when selected
  property p_dma_addr_high_zero;
    @(posedge core_clk) disable iff (!core_rstn)
    s1_psel && s1_penable |-> (s1_paddr[31:16] == 0);
  endproperty
  assert property (p_dma_addr_high_zero)
    else $error("DMA: High bits non-zero in paddr 0x%08h", s1_paddr);

  // GPIO: addr_width=12, so paddr[31:12] must be x or 0 when selected
  property p_gpio_addr_high_zero;
    @(posedge core_clk) disable iff (!core_rstn)
    s2_psel && s2_penable |-> (s2_paddr[31:12] == 0);
  endproperty
  assert property (p_gpio_addr_high_zero)
    else $error("GPIO: High bits non-zero in paddr 0x%08h", s2_paddr);
`endif

  //**************************************************************************
  // Slave 0: I2C Controller
  //**************************************************************************
  wire i2c_intr_done, i2c_intr_err;

  i2c_controller #(
    .ADDR_WIDTH(12),
    .DATA_WIDTH(32)
  ) u_i2c_ctrl (
    .clk       (core_clk),
    .rstn      (core_rstn),
    .psel      (s0_psel),
    .penable   (s0_penable),
    .pwrite    (s0_pwrite),
    .paddr     (s0_paddr[11:0]),
    .pwdata    (s0_pwdata),
    .prdata    (s0_prdata),
    .pready    (s0_pready),
    .pslverr   (s0_pslverr),
    .scl       (i2c_scl),
    .sda       (i2c_sda),
    .intr_done_o(i2c_intr_done),
    .intr_err_o (i2c_intr_err)
  );

  //**************************************************************************
  // Slave 1: OT DMA Controller
  //**************************************************************************
  wire dma_intr_done, dma_intr_chunk, dma_intr_err;

  ot_dma_core u_ot_dma (
    .clk_i           (core_clk),
    .rst_ni          (core_rstn),
    .psel            (s1_psel),
    .penable         (s1_penable),
    .pwrite          (s1_pwrite),
    .paddr           (s1_paddr[15:0]),
    .pwdata          (s1_pwdata),
    .prdata          (s1_prdata),
    .pready          (s1_pready),
    .pslverr         (s1_pslverr),
    .intr_dma_done_o     (dma_intr_done),
    .intr_dma_chunk_done_o(dma_intr_chunk),
    .intr_dma_error_o    (dma_intr_err),
    .host_addr_o    (dma_host_addr_o),
    .host_req_o     (dma_host_req_o),
    .host_we_o      (dma_host_we_o),
    .host_wdata_o   (dma_host_wdata_o),
    .host_gnt_i     (dma_host_gnt_i),
    .host_rdata_i   (dma_host_rdata_i),
    .host_rvalid_i  (dma_host_rvalid_i),
    .host_err_i     (dma_host_err_i)
  );

  //**************************************************************************
  // Slave 2: GPIO Controller
  //**************************************************************************
  wire gpio_intr;

  gpio_ctrl #(
    .NUM_PINS  (8),
    .ADDR_WIDTH(12),
    .DATA_WIDTH(32)
  ) u_gpio (
    .clk       (core_clk),
    .rstn      (core_rstn),
    .psel      (s2_psel),
    .penable   (s2_penable),
    .pwrite    (s2_pwrite),
    .paddr     (s2_paddr[11:0]),
    .pwdata    (s2_pwdata),
    .prdata    (s2_prdata),
    .pready    (s2_pready),
    .pslverr   (s2_pslverr),
    .gpio_in   (gpio_in),
    .gpio_out  (gpio_out),
    .gpio_oe   (gpio_oe),
    .intr_o    (gpio_intr)
  );

  //**************************************************************************
  // Interrupt Controller
  //**************************************************************************
  // IRQ sources: bit[7]=gpio, bit[5]=dma_err, bit[4]=dma_chunk, bit[3]=dma_done,
  //             bit[1]=i2c_err, bit[0]=i2c_done
  wire [7:0] irq_sources;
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

  // Trigger types: 2 bits per source, packed as [15:0]
  // source 0: level_high(00), 1: edge_rising(10), 2: -, 3: level_high(00),
  // source 4: level_high(00), 5: edge_rising(10), 6: -, 7: level_high(00)
  wire [15:0] irq_trig_type;
  assign irq_trig_type = 16'b00_00_10_00_00_00_10_00;

  // Priority: 4 bits per source, packed as [31:0]
  // source 0: 3, 1: 7, 2: 7, 3: 2, 4: 4, 5: 6, 6: 7, 7: 5
  wire [31:0] irq_priority;
  assign irq_priority = 32'h77_64_72_30;

  wire [7:0] irq_pending, irq_active;

  irq_controller u_irq_ctrl (
    .clk           (core_clk),
    .rstn          (core_rstn),
    .irq_sources_i (irq_sources),
    .trigger_type_i(irq_trig_type),
    .priority_i    (irq_priority),
    .enable_i      (8'hFF),
    .irq_o         (cpu_irq_o),
    .irq_vector_o  (cpu_irq_vector_o),
    .irq_ack_i     (cpu_irq_ack_i),
    .pending_o     (irq_pending),
    .active_o      (irq_active),
    .clear_i       (8'h00),
    .sw_irq_en_i   (1'b0),
    .sw_irq_id_i   (3'h0)
  );

endmodule
