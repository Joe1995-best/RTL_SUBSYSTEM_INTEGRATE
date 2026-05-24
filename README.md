# RTL_SUBSYSTEM_INTEGRATE

**Subsystem-level RTL integration and verification environment.**

Built on top of [RTL_BUG_INJECT](https://github.com/Joe1995-best/RTL_BUG_INJECT) — this repo takes individual IPs and wires them together into a real subsystem, then provides a mutation-tested verification environment to validate the interconnect.

---

## What Is This?

RTL_BUG_INJECT tests whether your AI verification flow can catch bugs in a **single IP**.  
RTL_SUBSYSTEM_INTEGRATE takes the next step: it assembles multiple IPs into a **connected subsystem** and checks whether your verification catches **integration-level bugs** — wrong address maps, misrouted interrupts, crossed clock domains, broken DMA paths.

```
                      APB Bus Matrix (1 Master × 3 Slaves)
         ┌──────────────┐
CPU ────►│ APB Crossbar │────► 0x4000_xxxx  I2C Controller
(Master) │              │────► 0x4001_xxxx  OT DMA Core
         │              │────► 0x4002_xxxx  GPIO Controller
         └──────────────┘
                ▼ PSLVERR on unmapped regions
         ┌──────────────┐
         │ IRQ Controller│◄─── I2C done/err, DMA done/chunk/err, GPIO change
         └──────────────┘
                ▼ IRQ + vector
               CPU
```

---

## Repository Structure

```
RTL_SUBSYSTEM_INTEGRATE/
├── rtl/
│   ├── bus/            apb_crossbar.sv        — 1M×3S APB bus matrix
│   ├── decoder/        addr_decoder.sv        — address decode + SVA assertions
│   ├── irq/            irq_controller.sv      — 8-source priority IRQ controller
│   ├── clk/            clk_rst_gen.sv         — clock divider + reset synchronizer
│   ├── ips/
│   │   ├── i2c_controller/  i2c_controller.sv — APB slave I2C master
│   │   ├── ot_dma/          ot_dma_core.sv    — OpenTitan DMA (adapted)
│   │   └── gpio_ctrl.sv                       — GPIO with interrupt-on-change
│   └── integration/    subsystem_top.sv       — top-level integration
├── tb/
│   └── subsystem/      tb_subsystem.sv        — functional testbench (8 tests)
├── engines/
│   └── subsystem_mutator.py                   — subsystem-level mutation engine
├── schemas/
│   ├── subsystem/      subsystem_spec_example.yml
│   ├── bus/            bus_spec_example.yml
│   ├── addr/           addr_map_example.yml
│   ├── irq/            irq_spec_example.yml
│   ├── clk/            clk_spec_example.yml
│   └── rst/            reset_spec_example.yml
└── scripts/
    └── build_sim.py    — compile + run with iverilog/vvp
```

---

## Quick Start

### Requirements

- [iverilog](https://github.com/steveicarus/iverilog) (v11+)
- Python 3.8+

### Compile & Simulate

```bash
git clone https://github.com/Joe1995-best/RTL_SUBSYSTEM_INTEGRATE.git
cd RTL_SUBSYSTEM_INTEGRATE

# Compile all RTL + TB
python scripts/build_sim.py compile

# Run simulation
python scripts/build_sim.py sim

# Compile + run in one shot
python scripts/build_sim.py all
```

### Expected Output

```
========================================
  RTL_SUBSYSTEM_INTEGRATE - Functional Sim
========================================

--- Test 1: I2C Controller (0x4000_0000) ---
  PASS I2C ctrl: enable+speed (0x5)
  PASS I2C clk_div=0x28

--- Test 2: GPIO Controller (0x4002_0000) ---
  PASS GPIO output_en = 0x0F
  PASS GPIO data_out = 0xA5
  INFO: GPIO data_in = 0xa5

--- Test 3: OT DMA Controller (0x4001_0000) ---
  PASS DMA src_addr_lo = 0x1000_0000
  PASS DMA dst_addr_lo = 0x2000_0000
  PASS DMA total_size = 16

--- Test 4: Address decode (unmapped 0x4003_0000) ---
  PASS PSLVERR on unmapped addr

--- Test 5: GPIO interrupt-on-change ---
  PASS GPIO interrupt triggered

========================================
  RESULTS: 8 PASS  0 FAIL  *** ALL TESTS PASSED ***
========================================
```

---

## Address Map

| Slave          | Base Address   | Size   | Description              |
|----------------|---------------|--------|--------------------------|
| I2C Controller | `0x4000_0000` | 64KB   | APB I2C master           |
| OT DMA Core    | `0x4001_0000` | 64KB   | OpenTitan DMA (adapted)  |
| GPIO           | `0x4002_0000` | 64KB   | 8-pin GPIO + interrupt   |
| *(unmapped)*   | others        | —      | PSLVERR                  |

### I2C Register Map

| Offset | Name      | Description                          |
|--------|-----------|--------------------------------------|
| 0x00   | ctrl      | `[0]` enable, `[2:1]` speed_sel      |
| 0x04   | status    | `[0]` busy, `[1]` done (w1c), `[2]` err (w1c) |
| 0x08   | tx_data   | `[23:16]` slave_addr, `[8]` R/W, `[7:0]` data |
| 0x0C   | rx_data   | `[7:0]` received byte                |
| 0x10   | clk_div   | `[15:0]` SCL clock divider           |

---

## Subsystem-Level Mutation Operators

The `subsystem_mutator.py` engine extends RTL_BUG_INJECT with 9 subsystem-level operators:

| Operator | Score | Injection Point       | Description                         |
|----------|-------|-----------------------|-------------------------------------|
| SS-CONN  | 98    | subsystem_top.sv      | Cross-connect IP ports              |
| SS-BASE  | 94    | apb_crossbar.sv       | Shift slave base address by +0x1000 |
| SS-BUS   | 96    | apb_crossbar.sv       | Swap two slave select signals       |
| SS-IRQ   | 85    | subsystem_top.sv      | Swap IRQ source bit positions       |
| SS-CLK   | 90    | subsystem_top.sv      | Wrong clock connected to one IP     |
| SS-RST   | 75    | subsystem_top.sv      | Wrong reset polarity on one IP      |
| SS-CDC   | 88    | clk_rst_gen.sv        | Remove CDC synchronizer             |
| SS-DMA   | 92    | ot_dma_core.sv        | Swap read/write channel addresses   |
| SS-PARAM | 80    | subsystem_top.sv      | Wrong parameter value passed to IP  |

### Usage

```python
from engines.subsystem_mutator import SubsystemMutator

mutator = SubsystemMutator("rtl/integration/subsystem_top.sv")

# Inject SS-IRQ: swap IRQ sources 0 and 3
mutant = mutator.inject("SS-IRQ", params={"src_a": 0, "src_b": 3})
print(mutant.diff)
```

---

## Skill Design

This repo maps cleanly to the chip architecture Skill hierarchy proposed in
[RTL_BUG_INJECT](https://github.com/Joe1995-best/RTL_BUG_INJECT):

| Layer | Skill Name      | Input Spec            | RTL Output               |
|-------|-----------------|-----------------------|--------------------------|
| L2    | bus_matrix      | bus_spec.yml          | apb_crossbar.sv          |
| L2    | addr_decoder    | addr_map.yml          | addr_decoder.sv          |
| L2    | irq_controller  | irq_spec.yml          | irq_controller.sv        |
| L2    | clock_manager   | clk_spec.yml          | clk_rst_gen.sv           |
| L2    | ip_integration  | subsystem_spec.yml    | subsystem_top.sv         |
| L2    | tb_subsystem    | subsystem_top.sv      | tb_subsystem.sv          |

---

## License

Apache-2.0 (following OpenTitan DMA component licensing)
