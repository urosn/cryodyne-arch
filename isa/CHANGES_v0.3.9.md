# Xcry ISA 0.3.9: changes

12 December 2026. Decision D-018 (K1-link, Ethernet between cards, no RoCEv2) and tasks 77, 78, 79, 80 of
isa/TASKS.md. All tests pass (`python3 -m pytest isa/tests`: 107 passed, 1 skipped).

## 1. K1-link (task 78, D-018)

`isa/K1LINK.md`: one link layer over two framings, raw 32G inside a card and Ethernet 100GBASE-R (EtherType 0x88B5)
on cables and through switches. 16-byte header (type, VC, last, e2e, 12-bit seq / ack, 16-bit nodes, tile, semaphore,
length, 40-bit address), Go-Back-N per link (per node pair through a switch), credits per virtual channel, ordering and
visibility rules as DMA.2D (task 62). Study behind it: `docs/eth_c2c/`, `step7/eth_c2c.py`.

## 2. ISA

- **DMA.NET td_dst, td_src** (custom-0, funct3 1, op 3, DMA queue): copy to tile `xcry_netdst[20:16]` of node
  `xcry_netdst[15:0]`, sem s on the destination tile after the last byte; completes on the last acknowledgement.
  Same type and layout on both sides; destination address local to the target (SRAM or DRAM_BASE + offset).
- CSR **xcry_netdst** (0x7CA) and **xcry_node** (0x7CB, read-only).
- NOC.*, DMA.* and SEM.SIGNAL.R to a chip of another card trap RANGE; such transfers go through DMA.NET.
- 56 → 58 instructions in the YAML count (DMA.NET; VQUANT.MX4 came in 0.3.7).

## 3. xcrysim

Timing keys `card_chips`, `net_bytes_per_cycle` (27), `net_ports` (1), `net_latency` (300), `net_switch_latency` (0).
DMA.NET inside a card uses the raw chip link (3 × 31 B per cycle), between cards the Ethernet port; time = setup +
bytes / bandwidth + 2 × latency (data, then the last acknowledgement). Tests: `isa/tests/test_v039.py` (8).

## 4. RTL prototype (task 80)

`isa/rtl/xcry_k1link.v`: K1-link controller on a 512-bit AXI-Stream to an Ethernet MAC (or raw PCS): Ethernet II header,
Go-Back-N with a replay buffer of 8 frames, cumulative ack in every frame, ACK after 4 frames or 64 idle cycles, one NAK
per gap, replay on timeout, receive FIFO of 64 beats with commit / rollback. `tb_k1link.v`: two links back to back,
400 frames each way of 1–17 beats (Icarus):

| Channel | Cycles | Replays (A / B) | Result |
| --- | --- | --- | --- |
| clean, MAC always ready | 3,652 (~98 % of the beats) | 0 / 0 | PASS |
| clean, MAC stalls 10 % | 4,050 | 0 / 0 | PASS |
| 3 % bad FCS + 2 % lost frames | 8,526 | 28 / 12 | PASS |
| 10 % bad FCS + 5 % lost frames | 22,084 | 58 / 70 | PASS |

Not yet: credits per VC, the e2e table for switches, link training, the V80 MAC wrapper (needs Vivado, task 73).
A lost last frame waits for the timeout (600 cycles in the test), which is why loss costs more than its share.

## 5. Files

- `isa/xcry.yaml` 0.3.9, `isa/XCRY_REFERENCA.md` (generated), `isa/K1LINK.md` (new), `isa/xcrysim/machine.py`.
- `isa/rtl/xcry_k1link.v`, `isa/rtl/tb_k1link.v` (new), `isa/rtl/README.md`.
- `isa/tests/test_v039.py` (new). `DECISIONS.md`: D-018. `docs/eth_c2c/RFQ_SerDes_Ethernet_IP.md` (task 79).
- `isa/pdf/build_v039.py` (made by `mk_v039.py` from build_v035.py): spec PDF 0.3.9 with appendix D (0.3.6–0.3.9).
