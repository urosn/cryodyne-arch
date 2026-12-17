# Xcry 0.4.5 — referenca instrukcija

Generisano iz `isa/xcry.yaml` (2026-12-17). Ne menjati rucno.

Ukupno: **65 instrukcija** (18 asinhronih, 47 sinhronih). Sistolicki nalozi postoje u dva primerka, MX0.* i MX1.*, po jedan za svaki niz u polju.

## Formati

- **A**: `op[31:29]`, `w[28:25]`, `rs2[24:20]`, `rs1[19:15]`, `funct3[14:12]`, `s[11:7]`, `opcode[6:0]` — w = semafor koji nalog ceka (0 = ne ceka, sem0-15); s = semafor koji javlja na kraju (0 = ne javlja, sem0-31; 0.3.2: 32 semafora po polju). Za NOC.* je s semafor na ciljnom polju.
- **R**: `funct7[31:25]`, `rs2[24:20]`, `rs1[19:15]`, `funct3[14:12]`, `rd[11:7]`, `opcode[6:0]`
- **I**: `sub[31:28]`, `arg[27:20]`, `rs1[19:15]`, `funct3[14:12]`, `rd[11:7]`, `opcode[6:0]`

## Tipovi podataka

| Kod | Tip | Bita | Blok |
| --- | --- | --- | --- |
| 0x0 | FP32 | 32 |   |
| 0x1 | BF16 | 16 |   |
| 0x2 | FP16 | 16 |   |
| 0x3 | FP8E4M3 | 8 |   |
| 0x4 | FP8E5M2 | 8 |   |
| 0x5 | MXFP4 | 4 | 32 E8M0 |
| 0x6 | NVFP4 | 4 | 16 FP8E4M3 |
| 0x7 | INT8 | 8 |   |
| 0x8 | U32 | 32 |   |

## Deskriptori tenzora (custom-0, funct3 = 0)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `TD.SET` | I | 0 | td(rd), x(rs1), field(arg) | sinhrona | `td[rd].field = x[rs1]  (polje bira arg)` |
| `TD.LD` | I | 1 | td(rd), x(rs1) | sinhrona | `td[rd] = SRAM[x[rs1] .. +16]  (128 bita, raspored kao u td_fields)` |
| `TD.ADV` | I | 2 | td(rd), x(rs1) | sinhrona | `td[rd].base += x[rs1]  (40-bitno sabiranje)` |

## DMA (custom-0, funct3 = 1)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `DMA.2D` | A | 0 | td_dst(rs2), td_src(rs1) | asinhrona (DMA) | `P(w); for r,c: dst[r][c] = cvt(src[r][c]); V(s)   # oblik iz dst; src i dst istog oblika; task 62: V(s) comes when the destination has acknowledged every byte (acknowledgement mesh), so the data is visible to any reader when sem s is raised; this is a few cycles after the last byte is sent (the simulator signals at the last byte); the same holds for GATHER, SCATTER, NOC.SEND and NOC.MCAST` |
| `DMA.GATHER` | A | 1 | td_dst(rs2), td_src(rs1) | asinhrona (DMA) | `P(w); tab = td[rs1+1] (U32); for i<n: blok(td_src.base + off_i) -> dst redovi [i*R .. i*R+R); V(s)   # R = td_src.rows; off_i = tab[i] (byte offset), or 0.4.3 (Xcry_Zsparse) with tab.layout bit1 = 1: off_i = tab[i] * td_src.stride (row index, as written by VCMPRS); without Xcry_Zsparse tab.layout bit1 = 1 traps ILLEGAL` |
| `DMA.SCATTER` | A | 2 | td_dst(rs2), td_src(rs1) | asinhrona (DMA) | `P(w); tab = td[rs2+1] (U32); for i<n: src redovi [i*R .. i*R+R) -> blok(td_dst.base + off_i); V(s)   # R = td_dst.rows; off_i as in DMA.GATHER (0.4.3: tab.layout bit1 = row indices, Xcry_Zsparse)` |
| `DMA.NET` | A | 3 | td_dst(rs2), td_src(rs1) | asinhrona (DMA) | `0.3.9 (D-018, K1LINK.md): P(w); copy src (local) -> td_dst.base in tile xcry_netdst[20:16] of node xcry_netdst[15:0] over K1-link; same dt and layout on both sides; sem s += 1 on the destination tile after the last byte is written; the order completes when the last frame is acknowledged` |
| `DMA.ROPE` | A | 4 | td_dst(rs2), td_src(rs1) | asinhrona (DMA), Xcry_Zkvrot | `P(w); pos = td[rs1+1] (U32, n = rows x cols = td_src.rows positions, one per row); cs = td[rs1+2] (BF16 or FP32, row p = [cos_0 .. cos_{h-1}, sin_0 .. sin_{h-1}], R = cs.cols = 2h); for r < td_src.rows: x = cvt_fp32(src[r]); c, s = cs[pos[r]]; for j < h: dst[r][j] = cvt(x[j] c_j - x[j+h] s_j), dst[r][j+h] = cvt(x[j+h] c_j + x[j] s_j); dst[r][R..cols) = cvt(x[R..cols)); V(s)   # 0.4.4: rotate-half within the first R columns, each product and the sum rounded to FP32; src and dst same shape, layout bit0 = 0, else ILLEGAL; R odd or R > cols traps SHAPE; pos[r] >= cs.rows traps RANGE and writes nothing; rs1 <= 5; without Xcry_Zkvrot ILLEGAL` |
| `DMA.ROPE2` | A | 5 | td_dst(rs2), td_src(rs1) | asinhrona (DMA), Xcry_Zkvrot | `P(w); as DMA.ROPE, reading td_src once; td_dst gets the first td_dst.cols columns of the DMA.ROPE result (R <= td_dst.cols <= td_src.cols, td_dst.rows = td_src.rows); td_raw = td[rs2+1] gets cvt(src) unrotated (td_raw.rows x td_raw.cols = td_src.rows x td_src.cols); V(s)   # 0.4.5: positions td[rs1+1], cos / sin td[rs1+2] as in DMA.ROPE; R > td_dst.cols traps SHAPE; other shape mismatches or layout bit0 set trap ILLEGAL; RANGE writes nothing to either destination; rs1 <= 5, rs2 <= 6; without Xcry_Zkvrot ILLEGAL; timing: both destinations share the tile DMA write port (kvrot_write_bytes_per_cycle, 64 B, D-019)` |

## Sistolicki niz (MX0 / MX1) (custom-0, funct3 = 2 / 3)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `MXn.CFG` | A | 0 | x(rs1), f(rs2) | asinhrona (MX) | `P(w); epilog = {act = x[1:0] (0 none, 1 SiLU, 2 GELU, 3 ReLU), bias = x[2] ? td[x[5:3]] : 0, scale = x[6] ? f[rs2] : 1.0, rowop = x[8:7] (0 none, 1 OSM online softmax, 2 NORM divide by l, 3 ROWSCALE by stat[r].col2), stat = td[x[11:9]], colscale = x[12] ? td[x[15:13]] (1 x N FP32, per output channel) : 1, mask = x[17:16] (0.3.1: 0 none, 1 keep col <= row, 2 keep col < row; masked = 0, or -inf with OSM), resid = x[18] (0.3.3, D-010: MX.ST stores the rounding remainder Y - cvt(Y, td_dst.dt) instead of Y)}; V(s)   # values captured at issue` |
| `MXn.LDW` | A | 1 | td_w(rs1) | asinhrona (MX) | `P(w); senka = dekvant(td_w) dopunjeno nulama do 64x64 (MXFP4 / NVFP4: do 128x64, dve tezine po celiji); V(s)   # radi uporedo sa MX.MM; 0.3.5 (task 28): an FP4 block of 128 x 64 loads in the same 64 cycles; task 76: FP8 weights in layout T (stored N x K) go through the transpose buffer and take about twice as long (RTL); compilers store FP8 weights K x N where they can` |
| `MXn.SWAP` | A | 2 |  | asinhrona (MX) | `P(w); ceka da se zavrse MX.LDW i MX.MM pre njega; aktivne, senka = senka, aktivne; V(s)` |
| `MXn.MM` | A | 3 | acc(rs2), td_a(rs1) | asinhrona (MX) | `P(w); A = dekvant(td_a) (M x K, M <= 256, K <= 64; 0.3.5: K <= 128 when td_a and the active weights are both FP4); acc[rs2][0:M, :] += A @ aktivne[0:K, :] u FP32; V(s)   # 0.3.1: acc0..acc7 = accumulator n & 1 from row 64 * (n >> 1); BF16/FP16 operands: 0.3.2 (D-010) the cell is FP8 only; the simulator charges such an MX.MM as the three FP8 passes hi*hi + hi*lo + lo*hi; 0.3.5 (task 28, D-011): FP4 x FP4 does two MACs per cell per cycle, so K = 128 costs the same M + 127 cycles; task 53 (RTL rules): td_a and the active weights must be the same kind (FP8 with FP8, MXFP4 with MXFP4), else trap SHAPE; BF16 / FP16 reach the array only as FP8 hi / lo passes (D-010), which the simulator charges but the hardware does not split itself; every activation row lies inside one 64-byte SRAM line` |
| `MXn.ZERO` | A | 4 | acc(rs2) | asinhrona (MX) | `P(w); acc[rs2] = 0; V(s)   # task 57: one cycle in the product (a clear bit per accumulator row: the next MX.MM writes instead of adding and MX.ST reads 0, as MX.MMZ); the RTL prototype clears one row per cycle` |
| `MXn.ST` | A | 5 | td_dst(rs1), acc(rs2) | asinhrona (MX) | `P(w); Y = acc[rs2][0:M, 0:N] * scale * colscale + bias; if rowop==OSM: m' = max(m, rowmax Y); P = exp(Y - m'); a = exp(m - m'); l = l*a + rowsum P; stat = (m', l, a); Y = P; if rowop==NORM: Y = Y / stat.l; Y = act(Y); if resid: Y = Y - cvt(Y, td_dst.dt); dst = cvt(Y, td_dst.dt); V(s)   # 0.3.3: resid gives the FP8 low part (D-010); 0.3: drains through the accumulator port, does not block MX.MM; task 53: rowop needs td_stat rows of 16 bytes (stride 16) and OSM / NORM need N = 64 columns (the drain has no lane enable); D-017: the drain port writes 128 B per cycle, so an FP32 row of 64 takes 2 cycles; task 74: exp and 1/x are approximations (exp relative error <= 2e-5, 1/x <= 1 FP32 ulp), so OSM / NORM / SiLU / GELU results may differ from exact FP32 by that much before rounding, and by 1 ulp of td_dst.dt after it (P in FP8 then moves an attention output by a few BF16 ulp)` |
| `MXn.MMZ` | A | 7 | acc(rs2), td_a(rs1) | asinhrona (MX) | `P(w); acc[rs2] tile rows 0:M = dekvant(td_a) @ aktivne[0:K, :] (overwrite, no accumulate); V(s)   # 0.3.1` |
| `MXn.RSCALE` | A | 6 | td_stat(rs1), acc(rs2) | asinhrona (MX) | `P(w); for r < td_stat.rows: acc[rs2][r, :] *= stat[r].alpha; V(s)   # 0.3: online-softmax rescale of the output accumulator` |

## Vektorska jedinica: aritmetika i funkcije (custom-1, funct3 = 0)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `VADD` | R | 0 | v(rd), v(rs1), v(rs2) | sinhrona | `v[rd] = v[rs1] + v[rs2]` |
| `VSUB` | R | 1 | v(rd), v(rs1), v(rs2) | sinhrona | `v[rd] = v[rs1] - v[rs2]` |
| `VMUL` | R | 2 | v(rd), v(rs1), v(rs2) | sinhrona | `v[rd] = v[rs1] * v[rs2]` |
| `VFMA` | R | 3 | v(rd), v(rs1), v(rs2) | sinhrona | `v[rd] = v[rd] + v[rs1] * v[rs2]` |
| `VMAX` | R | 4 | v(rd), v(rs1), v(rs2) | sinhrona | `v[rd] = max(v[rs1], v[rs2])` |
| `VMIN` | R | 5 | v(rd), v(rs1), v(rs2) | sinhrona | `v[rd] = min(v[rs1], v[rs2])` |
| `VABS` | R | 6 | v(rd), v(rs1) | sinhrona | `v[rd] = \|v[rs1]\|   # 0.4.1 (Q-030): clears the sign bit, also for -0, inf and NaN (payload kept)` |
| `VADD.F` | R | 8 | v(rd), v(rs1), f(rs2) | sinhrona | `v[rd] = v[rs1] + f[rs2]` |
| `VSUB.F` | R | 9 | v(rd), v(rs1), f(rs2) | sinhrona | `v[rd] = v[rs1] - f[rs2]` |
| `VMUL.F` | R | 10 | v(rd), v(rs1), f(rs2) | sinhrona | `v[rd] = v[rs1] * f[rs2]` |
| `VFMA.F` | R | 11 | v(rd), v(rs1), f(rs2) | sinhrona | `v[rd] = v[rd] + v[rs1] * f[rs2]` |
| `VEXP` | R | 16 | v(rd), v(rs1) | sinhrona | `v[rd] = exp(v[rs1])` |
| `VRSQRT` | R | 17 | v(rd), v(rs1) | sinhrona | `v[rd] = 1/sqrt(v[rs1])` |
| `VRCP` | R | 18 | v(rd), v(rs1) | sinhrona | `v[rd] = 1/v[rs1]` |
| `VSILU` | R | 19 | v(rd), v(rs1) | sinhrona | `v[rd] = v[rs1] * sigmoid(v[rs1])` |
| `VGELU` | R | 20 | v(rd), v(rs1) | sinhrona | `v[rd] = gelu_tanh(v[rs1])` |
| `VCMPLT` | R | 21 | v(rd), v(rs1), v(rs2) | sinhrona | `v[rd][i] = v[rs1][i] < v[rs2][i] ? 1.0 : 0.0   # 0.3` |
| `VCMPEQ` | R | 22 | v(rd), v(rs1), v(rs2) | sinhrona | `v[rd][i] = v[rs1][i] == v[rs2][i] ? 1.0 : 0.0   # 0.3` |
| `VSEL` | R | 23 | v(rd), v(rs1), v(rs2) | sinhrona | `v[rd][i] = v[0][i] != 0 ? v[rs1][i] : v[rs2][i]   # 0.3, mask in v0` |
| `VQRES` | R | 24 | v(rd), v(rs1) | sinhrona | `v[rd] = v[rs1] - fp8e4m3(v[rs1])   # 0.3.3 (D-010): FP8 low part of a BF16 / FP32 value; VST of v[rs1] gives the high part` |

## Vektorska jedinica: memorija i redukcije (custom-1, funct3 = 1)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `VLD` | R | 0 | v(rd), td(rs1), x(rs2) | sinhrona | `v[rd][i] = cvt_fp32(elem(td[rs1], x[rs2] + i)), i < vl   # 0.3: vl <= 64 lanes` |
| `VST` | R | 1 | v(rd), td(rs1), x(rs2) | sinhrona | `elem(td[rs1], x[rs2] + i) = cvt(v[rd][i], td.dt), i < vl   # rd is the source here` |
| `VREDMAX` | R | 2 | f(rd), v(rs1) | sinhrona | `f[rd] = max_{i<vl} v[rs1][i]` |
| `VREDSUM` | R | 3 | f(rd), v(rs1) | sinhrona | `f[rd] = sum_{i<vl} v[rs1][i]  (FP32 RNE, fixed order)   # task 58: the order is numpy pairwise for n = vl <= 64: n < 8: ((0 + v0) + v1) + ... in sequence; else 8 strided partial sums r_j = v_j + v_{8+j} + ... over the first n - n % 8 elements, then ((r0 + r1) + (r2 + r3)) + ((r4 + r5) + (r6 + r7)), then the remaining n % 8 elements one by one` |
| `VBCAST` | R | 4 | v(rd), f(rs1) | sinhrona | `v[rd][i] = f[rs1], all 64 lanes` |
| `VQUANT.NV4` | R | 5 | v(rd), td(rs1), x(rs2) | sinhrona | `each block of 16 lanes of v[rd][0:vl] -> NVFP4 in td[rs1] at element x[rs2]: scale = FP8(max\|v\|/6), elems = FP4(v/scale)` |
| `VQUANT.MX4` | R | 9 | v(rd), td(rs1), x(rs2) | sinhrona | `0.3.7 (task 39): each block of 32 lanes of v[rd][0:vl] -> MXFP4 in td[rs1] at element x[rs2]: scale = 2^(floor(log2 max\|v\|) - 2) (E8M0), elems = FP4(v/scale)` |
| `VSETVL` | R | 6 | x(rd), x(rs1) | sinhrona | `vl = min(x[rs1], 64); x[rd] = vl   # 0.3` |
| `VREDARGMAX` | R | 7 | x(rd), v(rs1) | sinhrona | `x[rd] = first i < vl with v[rs1][i] = max   # 0.3` |
| `VTOPK` | R | 8 | v(rd), v(rs1), x(rs2) | sinhrona | `merge (v[rs1][i], x[rs2]+i), i < vl, into the sorted top-16 list (values v[rd], indices v[rd+1] as exact FP32 integers); 4 cycles   # 0.3` |
| `VHIST` | R | 10 | v(rd), v(rs1), f(rs2) | sinhrona, Xcry_Zsparse | `for i < vl: x = v[rs1][i]; if x is not NaN: b = clamp(floor((x - f[rs2]) * f[rs2+1]), 0, 63); v[rd][b] += 1.0   # 0.4.3: 64 bins, counts accumulate (clear v[rd] first), exact FP32 integers below 2^24; -inf -> bin 0, +inf -> bin 63; rs2 <= 30; the product (x - f[rs2]) * f[rs2+1] is rounded to FP32 before floor` |
| `VCMPRS` | R | 11 | x(rd), td(rs1), x(rs2) | sinhrona, Xcry_Zsparse | `for i < vl, in order: if v[0][i] != 0: elem(td[rs1], x[rd]) = x[rs2] + i (U32); x[rd] += 1   # 0.4.3: stream compaction of the lane indices where the mask v0 is set (top-k after a threshold, MoE token lists, top-p); td[rs1] is U32 in local SRAM; an index past rows x cols traps RANGE and writes nothing` |

## Jedinica stanja (STU) (custom-2, funct3 = 0)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `STU.LD` | R | 0 | td(rs1) | sinhrona | `S = cvt_fp32(td[rs1]) (dv x dk, najvise 128 x 128); STU pamti td za STU.ST` |
| `STU.ST` | R | 1 | td(rs1) | sinhrona | `td[rs1] = cvt(S, td.dt)` |
| `STU.SCALE` | R | 2 | f(rs1) | sinhrona | `S = f[rs1] * S` |
| `STU.RANK1` | R | 3 | f(rd), td_a(rs1), td_b(rs2) | sinhrona | `S = S + f[rd] * a b^T   (a: dv, b: dk)` |
| `STU.DELTA` | R | 4 | f(rd), td_k(rs1), td_v(rs2) | sinhrona | `u = S k; S = S + f[rd] * (v - u) k^T   # posle STU.SCALE(alpha) daje korak Gated DeltaNet` |
| `STU.QRY` | R | 5 | td_o(rd), td_q(rs1) | sinhrona | `o = S q -> td[rd]` |
| `STU.DSCALE` | R | 6 | td_a(rs1) | sinhrona, Xcry_Zdgate | `S = S Diag(a), a = td[rs1] (dk values, FP32 compute): column j of S times a[j]   # 0.4.3 (rev E): channel-wise decay of the state (Kimi Delta Attention, GLA, Mamba-2 per channel); any finite a, negative allowed; rd and rs2 must be 0 (reserved), else ILLEGAL` |

## Jedinica stanja: asinhroni koraci (STU.GDN) (custom-2, funct3 = 3)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `STU.GDN` | A | 0 | td_n(rs1), td_g(rs2) | asinhrona (STU) | `P(w); S=td[n], K=td[n+1], V=td[n+2], Q=td[n+3], O=td[n+4], g=td[rs2] (T x 2 FP32: alpha, beta); for t < T: S = a_t S; u = S k_t; S += b_t (v_t - u) k_t^T; o_t = S q_t; one pass over the rows of S, S read and written once; V(s)   # 0.3, asynchronous; task 64: S in FP16 keeps subnormals (values below 6.1e-5 round to nearest even as IEEE FP16, no flush to zero)` |
| `STU.GDN.V` | A | 1 | td_n(rs1), td_g(rs2) | asinhrona (STU), Xcry_Zdelta | `P(w); S, K, V, Q, O as STU.GDN; g = td[rs2] (T x (2 dk + dv), any FP type, computed in FP32): row t = [a_t (dk), b_t (dk), c_t (dv)]; for t < T: S = S Diag(a_t); u = S (b_t * k_t); S += (c_t * v_t - u) k_t^T; o_t = S q_t; V(s)   # 0.4.3 (rev E): gates per channel, no clamping (a, b, c may be negative or above 1); a_t = a 1, b_t = c_t = b 1 gives STU.GDN (same math; FP32 rounding order differs, bit-exact when b = 1); td_g.cols != 2 dk + dv traps SHAPE` |

## Sinhronizacija (custom-2, funct3 = 1)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `SEM.WAIT` | I | 0 | sem(arg) | sinhrona | `P(sem): jezgro ceka dok sem > 0, pa sem -= 1` |
| `SEM.SIGNAL` | I | 1 | sem(arg) | sinhrona | `V(sem): sem += 1 (lokalno)` |
| `SEM.SIGNAL.R` | I | 2 | sem(arg), x(rs1) | sinhrona | `sem += 1 na polju x[rs1]` |
| `BAR` | I | 3 | x(rs1) | sinhrona | `waits until every tile in mask x[rs1] (NTILES bits, <= 32) reaches BAR with the same mask; 0.3: barrier id = mask, generation counter, reusable` |
| `FENCE.ACC` | I | 4 |  | sinhrona | `ceka da svi redovi jedinica polja budu prazni i svi nalozi zavrseni` |

## Mreza na cipu (NoC) (custom-2, funct3 = 2)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `NOC.SEND` | A | 0 | td_dst(rs2), td_src(rs1) | asinhrona (DMA) | `P(w); kopija src -> dst u drugom polju (adresa iz td_dst); po prijemu sem s += 1 na CILJNOM polju` |
| `NOC.MCAST` | A | 1 | td_dst(rs2), td_src(rs1) | asinhrona (DMA) | `P(w); za svako polje t iz CSR xcry_mcast: kopija src -> lokalna adresa td_dst.base u polju t; sem s += 1 na svakom` |

## Kontrolni registri (CSR)

| CSR | Adresa | Opis |
| --- | --- | --- |
| `xcry_tileid` | 0x7C0 | 0.3: [4:0] tile, [7:5] chip, [15:8] NTILES; read-only |
| `xcry_fcsr` | 0x7C1 | zaokruzivanje (RNE) i zasicenje |
| `xcry_status` | 0x7C2 | zauzetost jedinica, zastavice gresaka |
| `xcry_ecc` | 0x7C3 | broj ECC gresaka, adresa poslednje |
| `xcry_pwr` | 0x7C4 | gasenje takta jedinica, nivo napajanja |
| `xcry_trap` | 0x7C5 | uzrok poslednjeg izuzetka jedinice |
| `xcry_mcast` | 0x7C6 | maska polja za NOC.MCAST (NTILES bits) |
| `xcry_wdog` | 0x7C7 | 0.3: watchdog limit in 1024-cycle units for any wait (SEM.WAIT, BAR, FENCE.ACC, queue head on w); 0 = off |
| `xcry_part` | 0x7C8 | 0.3: partition id (read-only for the tile; written by the chip controller) |
| `xcry_epc` | 0x7C9 | 0.3: issue PC of the order that raised the last unit exception |
| `xcry_netdst` | 0x7CA | 0.3.9 (D-018): DMA.NET target, [15:0] node, [20:16] tile; read at issue |
| `xcry_node` | 0x7CB | 0.3.9 (D-018): this chip's node id in the K1-link network; read-only for the tile |
| `xcry_isa` | 0x7CC | 0.4 (P-009): [7:0] sporedna verzija, [15:8] glavna verzija, [31:16] bitovi opcionih prosirenja (odeljak extensions); samo za citanje |
| `xcry_tprof` | 0x7CD | 0.4 (P-009): oznaka profila polja (odeljak tile_profile, T1 = 1); samo za citanje |
| `xcry_cyc` | 0x7D0 | brojac ciklusa |
| `xcry_mxbusy` | 0x7D1 | ciklusi u kojima niz racuna |
| `xcry_dmabytes` | 0x7D2 | preneti bajtovi |
| `xcry_hpm3` | 0x7D3 | 0.3: MX1 busy cycles |
| `xcry_hpm4` | 0x7D4 | 0.3: STU busy cycles |
| `xcry_hpm5` | 0x7D5 | 0.3: VPU busy cycles |
| `xcry_hpm6` | 0x7D6 | 0.3: core cycles stalled on a semaphore, BAR or full queue |
| `xcry_hpm7` | 0x7D7 | 0.3.7: cycles a unit waits for an SRAM bank, summed over units (port-cycles) |

## Verzija i profil polja (P-009)

`xcry_isa` (rev D: 0x00000004, rev E: 0x000F0004; glavna.sporedna = 0.4); nedodeljene reci u custom-0..3 izazivaju ILLEGAL, kao i instrukcija prosirenja koje revizija nema. Politika: `isa/XCRY_VERZIJE.md`.

### Profil T1 (`xcry_tprof` = 1)

| Parametar | Vrednost |
| --- | --- |
| chips | K1-22rD (D-48, D-64), K1-14rE-96 (E-96; rev E adds the extensions of section revisions) |
| core | RV32IMF |
| mx_arrays | 2 |
| mx_rows | 64 |
| mx_cols | 64 |
| mx_weight_rows | 128 |
| acc_per_array | 2 |
| acc_rows | 256 |
| acc_cols | 64 |
| sram_bytes | 2621440 |
| sram_banks | 32 |
| sram_bank_bytes | 81920 |
| sram_interleave | 64 |
| xregs | 32 |
| fregs | 32 |
| vregs | 32 |
| vreg_elems | 64 |
| td_regs | 8 |
| semaphores | 32 |
| semaphores_w | 16 |

### Opciona prosirenja

- `Xcry_Zsparse`: bit 0 u xcry_isa[31:16] — VHIST, VCMPRS; DMA.GATHER / DMA.SCATTER table of row indices (layout bit1)
- `Xcry_Zdgate`: bit 1 u xcry_isa[31:16] — STU.DSCALE: channel-wise decay of the STU state (P-014 hook name, Q-028)
- `Xcry_Zdelta`: bit 2 u xcry_isa[31:16] (trazi Xcry_Zdgate) — STU.GDN.V: fused delta step with per-channel gates, level 1 (level 2, STU.ROT and STU.GDN.R, is reserved for the 2nd generation)
- `Xcry_Zkvrot`: bit 3 u xcry_isa[31:16] — DMA.ROPE, DMA.ROPE2 (0.4.5): RoPE of the keys in the DMA transfer, position per row, cos / sin table in tile SRAM (P-012, Q-027; added to rev E 2026-12-17)

### Revizije cipa

| Revizija | Cipovi | Profil polja | Prosirenja | xcry_isa |
| --- | --- | --- | --- | --- |
| D | K1-22rD-48, K1-22rD-64 | T1 | nema | 0x00000004 |
| E | K1-14rE-96 | T1 | Xcry_Zsparse, Xcry_Zdgate, Xcry_Zdelta, Xcry_Zkvrot | 0x000F0004 |

## Vremenski model simulatora (procena)

| Parametar | Vrednost |
| --- | --- |
| clock_ghz | 0.9 |
| core_cpi | 1 |
| issue_queue_depth | 8 |
| mx_ldw_cycles | 64 |
| mx_fp4_kblocks | True |
| mx_fp4_x2 | True |
| mx_16bit_ldw_loads | 2 |
| bank_model | True |
| bank_arb | cycle |
| mx_mm_cycles | M + 127 |
| mx_pipelined | True |
| epi_shared_cycles | 2 |
| mx_drain_port_bytes | 128 |
| mx_drain_latency | 8 |
| mx_st_cycles | M |
| dram_bytes_per_cycle | 50 |
| sram_bytes_per_cycle | 64 |
| noc_bytes_per_cycle | 192 |
| noc_hop_latency | 4 |
| dma_setup_cycles | 8 |
| vpu_cycles | 1 |
| kvrot_write_bytes_per_cycle | 64 |
| kvrot_write_banks | True |
| kvrot_model | eq3 |
| kvrot_read_ports | 3 |
| kvrot_row_extra_cycles | 2 |
| kvrot_fill_cycles | 10 |
| kvrot_group_rows | 16 |
| kvrot_group_bubble | 7 |
| kvrot_first_group_rows | 16 |
| kvrot_groups_in_flight | 2 |
| kvrot_pairs_per_cycle | 16 |
| vpu_hist_cycles | 2 |
| vpu_transcendental_cycles | 4 |
| stu_elems_per_cycle | 64 |
| stu_macs_per_cycle | 128 |
| mx_16bit_passes | 3 |
| stu_latency | 16 |
| vpu_lanes | 64 |
| vpu_sram_bytes_per_cycle | 128 |
| ntiles | 24 |
| mesh_cols | 6 |
| noc_model | ideal |
| lpddr_bytes_per_cycle | 1213 |
| mc_attach_bytes_per_cycle | 192 |
| dram_ctrl_model | uniform |
| dram_hash | none |
| c2c_bytes_per_cycle | 31 |
| c2c_ports | 3 |
| c2c_latency | 450 |
| card_chips | 0 |
| net_bytes_per_cycle | 27 |
| net_ports | 1 |
| net_latency | 300 |
| net_switch_latency | 0 |
