# Request for quotation: SerDes PHY and Ethernet MAC / PCS / RS-FEC IP (task 79, D-018)

Draft, 12 December 2026. To be sent to the design service partner (item 22 / TASKS 7, 9) and to IP vendors. Replace
the bracketed fields before sending. Reply wanted within 2–4 weeks.

## Context

[Company] is designing an AI inference accelerator (digital, PCIe card, 2–4 chips per card). The first silicon is a
test chip on a multi-project wafer; the product follows about 18 months later. Chips connect inside a card over short
board traces and between cards over copper cables (DAC up to 3 m) and, optionally, through standard Ethernet switches.

## Processes

1. Samsung Foundry 14 nm (14LPP or 14LPU), test chip on MPW, product in volume.
2. GlobalFoundries 22FDX, as an alternative for the product.

Please quote for each process you support and state silicon status (silicon-proven, test chip, in development).

## Items

| # | Item | Quantity per chip | Notes |
| --- | --- | --- | --- |
| A | Multi-protocol SerDes PHY, NRZ, up to 32 Gb/s per lane | test chip: 8 lanes (2 × x4); product: 24 lanes (6 × x4) | Must also run 25.78125 Gb/s for 25GBASE-R / 100GBASE-CR4 / KR4. PCIe 5.0 support is welcome but not required on these lanes |
| B | Option: PAM4 SerDes at 53.125 Gb/s (50GBASE-R lanes, 200 / 400GBASE-R) | same lane counts | Only if available on the process; area and power per lane |
| C | 100G Ethernet MAC + PCS (100GBASE-R) with RS-FEC (528,514) | test chip: 2; product: 6 | Option to bypass RS-FEC on short links; AXI-Stream or similar 512-bit user interface; FEC latency figure required |
| D | Option: 400G MAC + PCS + RS-FEC (544,514) | product: 3 | Only together with B |
| E | Raw PCS mode on A (128b/130b or 64b/66b framing without Ethernet MAC) | — | We run our own link layer over it inside a card; please state whether the PHY offers a raw / custom PCS interface |

## Information requested for each item

1. License fee: test chip (MPW) and product, per-project or per-use; royalties if any.
2. Area per lane (A, B) or per instance (C, D), including PLLs and shared blocks, for the stated process; edge length
   per x4 macro (the chip edge is shared with LPDDR5X PHYs).
3. Power: pJ/bit at full rate, idle power per powered lane, power-down modes and wake time.
4. Latency: PHY TX + RX, PCS, RS-FEC (with and without FEC), MAC, in ns.
5. Reach: board trace and DAC cable loss budget at 25.78 and 32 Gb/s; whether 32G NRZ can drive a 1–3 m cable
   between two PCIe slots without a retimer.
6. Deliverables: hard macro views, models (IBIS-AMI), verification IP, integration support, test chip results.
7. Lead time to delivery of views for an MPW tapeout in [quarter, year].
8. FPGA interoperability: whether the MAC / PCS interoperates with the AMD Versal hard Ethernet MACs and with
   standard 100G NICs (we use these for bring-up).

## Our use

Link layer is our own (header of 16 bytes over Ethernet II frames with EtherType 0x88B5, Go-Back-N retransmission,
credit flow control); we do not need RDMA / RoCE, TCP offload or IEEE 1588 timestamping.
