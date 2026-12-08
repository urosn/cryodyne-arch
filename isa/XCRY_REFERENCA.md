# Xcry 0.2 — referenca instrukcija

Generisano iz `isa/xcry.yaml` (2026-12-09). Ne menjati rucno.

Ukupno: **46 instrukcija** (11 asinhronih, 35 sinhronih). Sistolicki nalozi postoje u dva primerka, MX0.* i MX1.*, po jedan za svaki niz u polju.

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
| `MXn.CFG` | A | 0 | x(rs1), f(rs2) | asinhrona (MX) | `P(w); epilog = {act = x[rs1][1:0] (0 nista, 1 SiLU, 2 GELU, 3 ReLU), bias = x[rs1][2] ? td[x[rs1][5:3]] : 0, scale = x[rs1][6] ? f[rs2] : 1.0}; V(s)   # vrednosti se citaju pri izdavanju` |
| `MXn.LDW` | A | 1 | td_w(rs1) | asinhrona (MX) | `P(w); senka = dekvant(td_w) dopunjeno nulama do 64x64; V(s)   # radi uporedo sa MX.MM` |
| `MXn.SWAP` | A | 2 |  | asinhrona (MX) | `P(w); ceka da se zavrse MX.LDW i MX.MM pre njega; aktivne, senka = senka, aktivne; V(s)` |
| `MXn.MM` | A | 3 | acc(rs2), td_a(rs1) | asinhrona (MX) | `P(w); A = dekvant(td_a) (M x K, M <= 256, K <= 64); acc[rs2][0:M, :] += A @ aktivne[0:K, :] u FP32; V(s)` |
| `MXn.ZERO` | A | 4 | acc(rs2) | asinhrona (MX) | `P(w); acc[rs2] = 0; V(s)` |
| `MXn.ST` | A | 5 | td_dst(rs1), acc(rs2) | asinhrona (MX) | `P(w); Y = act(acc[rs2][0:M, 0:N] * scale + bias); dst = cvt(Y, td_dst.dt), M x N iz td_dst; V(s)` |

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

## Vektorska jedinica: memorija i redukcije (custom-1, funct3 = 1)

| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |
| --- | --- | --- | --- | --- | --- |
| `VLD` | R | 0 | v(rd), td(rs1), x(rs2) | sinhrona | `v[rd][i] = cvt_fp32(elem(td[rs1], x[rs2] + i)), i < 16   # elementi redom po redovima` |
| `VST` | R | 1 | v(rd), td(rs1), x(rs2) | sinhrona | `elem(td[rs1], x[rs2] + i) = cvt(v[rd][i], td.dt), i < 16   # rd je ovde izvor` |
| `VREDMAX` | R | 2 | f(rd), v(rs1) | sinhrona | `f[rd] = max_i v[rs1][i]` |
| `VREDSUM` | R | 3 | f(rd), v(rs1) | sinhrona | `f[rd] = sum_i v[rs1][i]  (FP32, stablo redom)` |
| `VBCAST` | R | 4 | v(rd), f(rs1) | sinhrona | `v[rd][i] = f[rs1]` |
| `VQUANT.NV4` | R | 5 | v(rd), td(rs1), x(rs2) | sinhrona | `blok od 16 elemenata v[rd] -> NVFP4 u td[rs1] na elementu x[rs2]: skala = FP8(max\|v\|/6), elementi = FP4(v/skala)` |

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
| `BAR` | I | 3 | x(rs1) | sinhrona | `ceka dok sva polja iz maske x[rs1] (24 bita) ne stignu do BAR sa istom maskom` |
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
| mx_st_cycles | M |
| dram_bytes_per_cycle | 50 |
| sram_bytes_per_cycle | 64 |
| noc_bytes_per_cycle | 64 |
| noc_hop_latency | 4 |
| dma_setup_cycles | 8 |
| vpu_cycles | 1 |
| vpu_transcendental_cycles | 4 |
| stu_elems_per_cycle | 64 |
