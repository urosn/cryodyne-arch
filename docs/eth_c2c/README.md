# Ethernet kao veza čip–čip (C2C) za K1 — po uzoru na Tenstorrent

PDF: `CRYODYNE_K1_Ethernet_C2C.pdf` (12. dec 2026). Model: `step7/eth_c2c.py` → `step7/results/eth_c2c_*.csv`.
Pravljenje: `python3 step7/eth_c2c.py && CRYODYNE_FONTS=<Inter> python3 docs/eth_c2c/build.py`.

**Zaključak.** Tenstorrent ne koristi RoCEv2: Ethernet PHY + MAC na čipu, TT-link zaglavlje 16 B sa Go-Back-N,
rutiranje (TT-Fabric) u firmveru, direktna 2D mreža bez svičeva. Za K1: jedan 32G SerDes, sloj veze K1-link,
dva načina okvira (sirov 32G unutar kartice, Ethernet 100GBASE-R na kablovima / kroz svič). RoCEv2 ne.
Port x8: 28,4 GB/s (sopstveni) prema 24,4 GB/s (Ethernet 2×100G); +2,1 mm² na 14 nm; agenti po vatu −0,1 %.
K1 ima samo 3 porta, pa iznad Quad-a mora svič (torus traži 4+). Zadaci 77–81 u `isa/TASKS.md`, predlog P-007.

## Izvori (provereno 12. dec 2026)
- tt-metal `tech_reports/EthernetMultichip/BasicEthernetGuide.md` — Wormhole 16 × 100 Gb/s, paket 16–1500 B, ~500–650 ns po skoku, Galaxy 4×8.
- tt-metal `tech_reports/TT-Fabric/TT-Fabric-Architecture.md` — TT-link (16 B, Go-Back-N), compliance način, ravni rutiranja.
- tt-metal `tech_reports/Blackhole/BlackholeBringUpProgrammingGuide.md` — Blackhole 14 Ethernet jezgara, 2 RISC-V.
- The Register, 27. avg 2024 — Blackhole 10 × 400 Gb/s; Galaxy 4×8.
- docs.tenstorrent.com `galaxy-blackhole.pdf` — 14 QSFP-DD 800G po fioci, 2D torus, bez sviča.
- The Register, 28. apr 2026 — Galaxy Blackhole GA.
- corsix.org „Tenstorrent Wormhole Series Part 4“ — n300 veza dva čipa preko Etherneta.
- techzine.eu, 15. jul 2025 — Broadcom Tomahawk Ultra (250 ns, zaglavlje 10 B, LLR, CBFC); broadcom.com — ESUN / SUE-T.
- docs.amd.com DS1013 — Alveo V80, četiri QSFP56.
