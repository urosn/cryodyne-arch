# Start delay of the rotation engine (task 85, 17 Dec 2026)

Question: does the engine of `DMA.ROPE2` start too late, and would starting it right after the first group of 16
rows save cycles? (`rope_model.md` §5 first said that the RTL waits for pass A to request every row.)

## 1. What was measured

`tb_dma.v` now records the first cycle the engine of tile 0 runs (`rc_st`, counted from the order, printed as the
sixth number of `ROPE0`). `python3 cosim_units.py rope_start` runs six cases (16 lanes, 64 B port, FP8, R = 128) and
checks the start against a bound that does not grow with n except for the positions (4 B a row):

$$t_{start} \le 8 + \left\lceil \tfrac{4n}{64} \right\rceil + \left[\,44 + \left\lceil \tfrac{16\,D\,e}{128} \right\rceil\,\right]_{ROPE2} + 8 \tag{1}$$

(44 cycles of latency and 128 B/cycle are the LPDDR5X stubs of the test bench.) All six have 0 bytes of difference
from xcrysim and PASS:

| Case | n | D | start | bound (1) | whole instruction |
| --- | ---: | ---: | ---: | ---: | ---: |
| `DMA.ROPE`, SRAM → SRAM | 64 | 128 | 12 | 20 | 282 |
| `DMA.ROPE2`, LPDDR5X | 16 | 128 | 64 | 77 | 140 |
| `DMA.ROPE2`, LPDDR5X | 64 | 128 | 68 | 80 | 382 |
| `DMA.ROPE2`, LPDDR5X | 128 | 128 | 72 | 84 | 696 |
| `DMA.ROPE2`, LPDDR5X | 16 | 512 | 112 | 125 | 190 |
| `DMA.ROPE2`, LPDDR5X | 64 | 512 | 116 | 128 | 532 |

So the engine already starts once the first group is in; the earlier note was wrong. The check fails as it should
when the engine is made to wait for every row (group of 256 rows, tried and reverted): start 116 against 80 at
D = 128 and 308 against 128 at D = 512 (whole instruction 386 and 584).

## 2. A smaller first group (tried, not kept)

With a first group of 4 rows (the rest in groups of 16) the engine starts at 28–36 cycles at D = 128 and 64–68 at
D = 512, but the instruction does not get shorter:

| n | D | 16 rows first | 4 rows first |
| ---: | ---: | ---: | ---: |
| 16 | 128 | 140 | 140 |
| 64 | 128 | 382 | 382 |
| 128 | 128 | 696 | 696 |
| 16 | 512 | 190 | 214 |
| 64 | 512 | 532 | 556 |

Pass A fetches the next group only when the engine takes the previous one. The small group is rotated in about
20 cycles, then the engine waits a whole LPDDR5X latency for the next group, so the early start is lost again.

## 3. What would help (estimate, not built)

Equation (3) assumes the groups stream in back to back. The RTL keeps one group in flight because it knows a group
has arrived only when every byte it wrote has been acknowledged, and the acknowledgements (`ack_bytes` of
`xcry_nif.v`) carry only a byte count, the same for raw rows of pass A and rotated rows of the engine. With the two
told apart (for example one bit in the acknowledgement), pass A could keep fetching while the engine rotates, and
only then does a small first group pay off. By the cycles above (estimate, test bench LPDDR5X, n = 64): at D = 128
the engine is already busy all the time after its start (288 cycles, as equation (3)), so only the earlier start
counts, about 382 → 340; at D = 512 the read limits, about 532 → 400. On the whole chip, where the tiles share the
controllers, at most about 100 of 1 392 cycles at D = 512 (−7 %).
This touches `xcry_nif.v` and `xcry_dma.v`, not the ISA, the lanes or the port (D-019).
