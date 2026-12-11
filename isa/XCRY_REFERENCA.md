# Xcry 0.3.1 — referenca instrukcija

Generisano iz `isa/xcry.yaml` (2026-12-10). Ne menjati rucno.

Ukupno: **55 instrukcija** (14 asinhronih, 41 sinhronih). Sistolicki nalozi postoje u dva primerka, MX0.* i MX1.*, po jedan za svaki niz u polju.

## Formati

- **A**: `op[31:29]`, `w[28:25]`, `rs2[24:20]`, `rs1[19:15]`, `funct3[14:12]`, `s[11:7]`, `opcode[6:0]` — w = semafor koji nalog ceka (0 = ne ceka); s = semafor koji javlja na kraju (0 = ne javlja). Za NOC.* je s semafor na ciljnom polju.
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
| `DMA.2D` | A | 0 | td_dst(rs2), td_src(rs1) | asinhrona (DMA) | `P(w); for r,c: dst[r][c] = cvt(src[r][c]); V(s)   # oblik iz dst; src i dst istog oblika` |
| `DMA.GATHER` | A | 1 | td_dst(rs2), td_src(rs1) | asinhrona (DMA) | `P(w); tab = td[rs1+1] (U32); for i<n: blok(td_src.base + tab[i]) -> dst redovi [i*R .. i*R+R); V(s)   # R = td_src.rows` |
| `DMA.SCATTER` | A | 2 | td_dst(rs2), td_src(rs1) | asinhrona (DMA) | `P(w); tab = td[rs2+1] (U32); for i<n: src redovi [i*R .. i*R+R) -> blok(td_dst.base + tab[i]); V(s)   # R = td_dst.rows` |

## Sistolicki niz (MX0 / MX1) (custom-0, funct3 = 2 / 3)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `MXn.CFG` | A | 0 | x(rs1), f(rs2) | asinhrona (MX) | `P(w); epilog = {act = x[1:0] (0 none, 1 SiLU, 2 GELU, 3 ReLU), bias = x[2] ? td[x[5:3]] : 0, scale = x[6] ? f[rs2] : 1.0, rowop = x[8:7] (0 none, 1 OSM online softmax, 2 NORM divide by l, 3 ROWSCALE by stat[r].col2), stat = td[x[11:9]], colscale = x[12] ? td[x[15:13]] (1 x N FP32, per output channel) : 1, mask = x[17:16] (0.3.1: 0 none, 1 keep col <= row, 2 keep col < row; masked = 0, or -inf with OSM)}; V(s)   # values captured at issue` |
| `MXn.LDW` | A | 1 | td_w(rs1) | asinhrona (MX) | `P(w); senka = dekvant(td_w) dopunjeno nulama do 64x64; V(s)   # radi uporedo sa MX.MM` |
| `MXn.SWAP` | A | 2 |  | asinhrona (MX) | `P(w); ceka da se zavrse MX.LDW i MX.MM pre njega; aktivne, senka = senka, aktivne; V(s)` |
| `MXn.MM` | A | 3 | acc(rs2), td_a(rs1) | asinhrona (MX) | `P(w); A = dekvant(td_a) (M x K, M <= 256, K <= 64); acc[rs2][0:M, :] += A @ aktivne[0:K, :] u FP32; V(s)   # 0.3.1: acc0..acc7 = accumulator n & 1 from row 64 * (n >> 1); BF16/FP16 operands take two passes` |
| `MXn.ZERO` | A | 4 | acc(rs2) | asinhrona (MX) | `P(w); acc[rs2] = 0; V(s)` |
| `MXn.ST` | A | 5 | td_dst(rs1), acc(rs2) | asinhrona (MX) | `P(w); Y = acc[rs2][0:M, 0:N] * scale * colscale + bias; if rowop==OSM: m' = max(m, rowmax Y); P = exp(Y - m'); a = exp(m - m'); l = l*a + rowsum P; stat = (m', l, a); Y = P; if rowop==NORM: Y = Y / stat.l; dst = cvt(act(Y), td_dst.dt); V(s)   # 0.3: drains through the accumulator port, does not block MX.MM` |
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

## Vektorska jedinica: memorija i redukcije (custom-1, funct3 = 1)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `VLD` | R | 0 | v(rd), td(rs1), x(rs2) | sinhrona | `v[rd][i] = cvt_fp32(elem(td[rs1], x[rs2] + i)), i < vl   # 0.3: vl <= 64 lanes` |
| `VST` | R | 1 | v(rd), td(rs1), x(rs2) | sinhrona | `elem(td[rs1], x[rs2] + i) = cvt(v[rd][i], td.dt), i < vl   # rd is the source here` |
| `VREDMAX` | R | 2 | f(rd), v(rs1) | sinhrona | `f[rd] = max_{i<vl} v[rs1][i]` |
| `VREDSUM` | R | 3 | f(rd), v(rs1) | sinhrona | `f[rd] = sum_{i<vl} v[rs1][i]  (FP32, fixed tree order)` |
| `VBCAST` | R | 4 | v(rd), f(rs1) | sinhrona | `v[rd][i] = f[rs1], all 64 lanes` |
| `VQUANT.NV4` | R | 5 | v(rd), td(rs1), x(rs2) | sinhrona | `each block of 16 lanes of v[rd][0:vl] -> NVFP4 in td[rs1] at element x[rs2]: scale = FP8(max\|v\|/6), elems = FP4(v/scale)` |
| `VSETVL` | R | 6 | x(rd), x(rs1) | sinhrona | `vl = min(x[rs1], 64); x[rd] = vl   # 0.3` |
| `VREDARGMAX` | R | 7 | x(rd), v(rs1) | sinhrona | `x[rd] = first i < vl with v[rs1][i] = max   # 0.3` |
| `VTOPK` | R | 8 | v(rd), v(rs1), x(rs2) | sinhrona | `merge (v[rs1][i], x[rs2]+i), i < vl, into the sorted top-16 list (values v[rd], indices v[rd+1] as exact FP32 integers); 4 cycles   # 0.3` |

## Jedinica stanja (STU) (custom-2, funct3 = 0)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `STU.LD` | R | 0 | td(rs1) | sinhrona | `S = cvt_fp32(td[rs1]) (dv x dk, najvise 128 x 128); STU pamti td za STU.ST` |
| `STU.ST` | R | 1 | td(rs1) | sinhrona | `td[rs1] = cvt(S, td.dt)` |
| `STU.SCALE` | R | 2 | f(rs1) | sinhrona | `S = f[rs1] * S` |
| `STU.RANK1` | R | 3 | f(rd), td_a(rs1), td_b(rs2) | sinhrona | `S = S + f[rd] * a b^T   (a: dv, b: dk)` |
| `STU.DELTA` | R | 4 | f(rd), td_k(rs1), td_v(rs2) | sinhrona | `u = S k; S = S + f[rd] * (v - u) k^T   # posle STU.SCALE(alpha) daje korak Gated DeltaNet` |
| `STU.QRY` | R | 5 | td_o(rd), td_q(rs1) | sinhrona | `o = S q -> td[rd]` |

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

## Vremenski model simulatora (procena)

| Parametar | Vrednost |
| --- | --- |
| clock_ghz | 0.9 |
| core_cpi | 1 |
| issue_queue_depth | 8 |
| mx_ldw_cycles | 64 |
| mx_mm_cycles | M + 127 |
| mx_pipelined | True |
| mx_drain_latency | 8 |
| mx_st_cycles | M |
| dram_bytes_per_cycle | 50 |
| sram_bytes_per_cycle | 64 |
| noc_bytes_per_cycle | 64 |
| noc_hop_latency | 4 |
| dma_setup_cycles | 8 |
| vpu_cycles | 1 |
| vpu_transcendental_cycles | 4 |
| stu_elems_per_cycle | 64 |
| stu_macs_per_cycle | 128 |
| mx_16bit_passes | 2 |
| stu_latency | 16 |
| vpu_lanes | 64 |
| vpu_sram_bytes_per_cycle | 128 |
| ntiles | 24 |
| mesh_cols | 6 |
