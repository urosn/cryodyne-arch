# Xcry ISA 0.4.3: changes

17 December 2026. The first named extensions (P-009, P5) and the chip revision that has them: **rev E,
K1-14rE-96** (14 nm, 96 arrays in 48 tiles, tile profile T1; the name is in `IMENA.md`). Rev D (K1-22rD-48 /
-64) does not change: its `xcry_isa` still reads 0x00000004 and every new code traps ILLEGAL on it (P6).

The choice of extensions follows the review "Pet proširenja Xcry_Z" (17 Dec 2026): for the first 14 nm chip
Xcry_Zsparse and level 1 of Xcry_Zdelta; Xcry_Zsnap as a runtime convention; Xcry_Zlook, Xcry_Zmask and level 2
of Xcry_Zdelta stay reserved for the second generation (`XCRY_VERZIJE.md`, section 7).

## 1. Extensions, bits and revisions (`xcry.yaml`)

| Extension | Bit in `xcry_isa[31:16]` | Instructions | Requires |
| --- | --- | --- | --- |
| `Xcry_Zsparse` | 0 | `VHIST`, `VCMPRS`; row-index table for `DMA.GATHER` / `DMA.SCATTER` | |
| `Xcry_Zdgate` | 1 | `STU.DSCALE` | |
| `Xcry_Zdelta` | 2 | `STU.GDN.V` (level 1) | `Xcry_Zdgate` |

- `extensions` is now the registry of names and bits. The new section `revisions` says which chip has which
  extensions: D has none, E has all three. `xcry_isa` of a chip carries only the bits of its revision:
  rev D 0x00000004, rev E 0x00070004. The tile profile stays T1 on both (`xcry_tprof` = 1).
- Each new instruction has a field `ext`. On a chip without that extension the word is ILLEGAL, like an
  unassigned word (P6). The simulator checks this: `Chip(..., rev="D")` is the default, `rev="E"` enables the
  extensions.
- The names still without bits (Xcry_Zlexi, Xcry_Zkvrot, Xcry_Zmask, Xcry_Zmx6, Xcry_Zlnstat, Xcry_Zlook) are
  listed as reserved in a comment; they have no codes.

## 2. New instructions

| Instruction | Code | Semantics (short) | Cycles (estimate) |
| --- | --- | --- | --- |
| `VHIST v(rd), v(rs1), f(rs2)` | custom-1, funct3 1, funct7 10 | 64-bin histogram of `v[rs1][0:vl]`: bin = clamp(floor((x - f[rs2]) * f[rs2+1]), 0, 63), counts added to `v[rd]` | 2 (`vpu_hist_cycles`) |
| `VCMPRS x(rd), td(rs1), x(rs2)` | custom-1, funct3 1, funct7 11 | for each lane i < vl with `v0[i] != 0`, in order: write `x[rs2] + i` (U32) at element `x[rd]` of `td[rs1]`, then `x[rd] += 1` | 1 + ceil(4n / 128) |
| `STU.DSCALE td_a(rs1)` | custom-2, funct3 0, funct7 6 | S = S Diag(a): column j of the state times a[j] | ceil(dv dk / 64), as STU.SCALE |
| `STU.GDN.V td_n(rs1), td_g(rs2)` | custom-2, funct3 3, op 1 (async, STU) | as STU.GDN, with gates per channel: g row t = [a (dk), b (dk), c (dv)]; S = S Diag(a); u = S (b ⊙ k); S += (c ⊙ v − u) kᵀ; o = S q | T ceil((3 dv dk + dk + dv) / 128) + 16 |

And one extension of existing orders: in the table descriptor of `DMA.GATHER` (`td[rs1+1]`) and `DMA.SCATTER`
(`td[rs2+1]`), **layout bit 1** means the U32 entries are row indices; the block address is then
`base + index × stride` of the block descriptor. This is the form `VCMPRS` writes, so a selection goes from the
VPU to the DMA without the core converting indices into byte offsets. Without Xcry_Zsparse that bit traps
ILLEGAL (before 0.4.3 the bit was reserved and ignored by the simulator).

Details that are part of the definition:

- **VHIST.** NaN is not counted; −inf goes to bin 0, +inf to bin 63; the product is rounded to FP32 before
  `floor`. Counts are exact FP32 integers below 2^24. `rs2 ≤ 30` (it reads f[rs2] and f[rs2+1]); clear `v[rd]`
  with `VBCAST v[rd], f0` first.
- **VCMPRS.** `td[rs1]` must be U32 (else SHAPE) in local SRAM. If the indices would pass rows × cols of the
  table, the instruction traps RANGE and writes nothing. Besides threshold top-k, it serves MoE token lists per
  expert and top-p sampling.
- **STU.DSCALE.** `a` has dk values (columns of S, the key channels); any finite value, negative too. Fields
  rd and rs2 are reserved and must be 0, else ILLEGAL (P-013 applied to the new code).
- **STU.GDN.V.** No clamping of the gates: a may be negative and b, c above 1 (DeltaNet variants with
  β ∈ (0, 2), negative eigenvalues). With a = α·1 and b = c = β·1 it is the same math as STU.GDN; the FP32
  rounding order differs (b ⊙ k before the product), so the results are bit-exact only for β = 1 and agree to
  FP32 rounding otherwise (tested). `td_g.cols` must be 2 dk + dv, else SHAPE. Same limits as STU.GDN
  (td_n = td0..td3, S at most 128 × 128).

Formula of one STU.GDN.V step (token t; k, q have dk values, v has dv values, S is dv × dk):

$$S' = S\,\mathrm{Diag}(a_t) \tag{1}$$

$$S_{\text{new}} = S' + \bigl(c_t \odot v_t - S'(b_t \odot k_t)\bigr)\,k_t^{\top} \tag{2}$$

$$o_t = S_{\text{new}}\,q_t \tag{3}$$

## 3. Simulator, reference, tests

- `xcrysim/isa_def.py`: `InstrDef.ext`; `revision_extensions(y, rev)`; `isa_csr_value(y, rev)` (without `rev`
  it still ORs every bit, the 0.4.0 form used by `test_extension_bits_go_to_upper_half`). The loader checks that
  every `ext` and every revision name a known extension and that `requires` holds.
- `xcrysim/machine.py`: `Chip(rev=...)`, ILLEGAL for an extension instruction the revision lacks, `xcry_isa`
  per revision, the four instructions, the row-index table.
- `gen_ref.py`: the reference shows the extension of each instruction, the revisions table and `xcry_isa` per
  revision. It now also lists custom-2 funct3 3 (STU.GDN), which the generator had left out since 0.3.
- `tests/test_v043.py` (25 tests): revisions and CSR values, ILLEGAL on rev D for each new instruction
  (precise, at its PC), VHIST and VCMPRS against numpy, the row-index table for GATHER and SCATTER, a threshold
  top-k pipeline on one tile (histogram of 512 scores, threshold bin found by the core, compaction, gather of the
  chosen K rows), STU.DSCALE, STU.GDN.V against a numpy reference with gates outside [0, 1] and against STU.GDN
  with scalar gates. `tests/test_v040.py`: 385 free codes in used classes (was 389).

## 4. Not done in 0.4.3

- **RTL.** The RTL prototype is rev D: it decodes none of the new codes, which is the correct rev D behaviour
  (ILLEGAL). The RTL of the VPU histogram and compaction, the STU gate multipliers and the DMA index scaling is
  work for the rev E RTL.
- **Area and power.** Not synthesised. The review's estimates (Zsparse 0.5–2.5 mm², Zdelta level 1
  0.2–0.5 mm²) are guesses, not results.
- **Cycle counts** of the new instructions are estimates in `timing`, like every other number there (P4).
- **Xcry_Zkvrot** (P-012, proposed for the 14 nm chip) is not part of rev E without a separate decision.
