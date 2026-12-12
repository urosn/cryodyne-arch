# Xcry ISA 0.4.0: changes

12 December 2026. First steps of the version policy P-009 (`isa/XCRY_VERZIJE.md`, `DECISIONS.md`), which supports
Q-025 (AOT up to the tile, JIT up to the chip, `isa/Q025_AOT_JIT.md`). All tests pass
(`python3 -m pytest isa/tests`: 103 passed, 15 skipped; the skipped tests need RTL tools not present here).

## 1. Version and tile-profile CSRs (P-009, rule P7)

- **xcry_isa** (0x7CC, read-only): `[7:0]` minor, `[15:8]` major, `[31:16]` optional-extension bits from the new
  `extensions` section (empty until Xcry 1.0). For 0.4.0 it reads 0x00000004.
- **xcry_tprof** (0x7CD, read-only): tile-profile id; T1 = 1.
- Writing either traps ILLEGAL, like the other read-only CSRs.

The driver reads both once when it loads a model package and chooses a precompiled kernel body or the JIT path.

## 2. Tile profile T1 (`tile_profile` in xcry.yaml)

The parameters a precompiled kernel body depends on, in one place: 2 arrays 64 × 64 with up to 128 weight rows,
2 accumulators of 256 × 64 FP32 per array, 2.5 MB SRAM in 32 banks of 80 KB with 64-byte interleave, 32 x / f / v
registers with 64 FP32 elements per v register, 8 tensor descriptors, 32 semaphores (w reaches sem0–15), RV32IMF.
Tile count, chip count, NoC and DRAM are not in the profile, and VPU lane count and all latencies are timing.
A test checks every value against xcrysim; the reference shows the profile.

## 3. Unassigned words trap ILLEGAL (rule P6)

- `custom-3` stays reserved for future named extensions.
- Every word in custom-0..3 that does not decode is ILLEGAL: 390 free codes in the used classes and 22 empty
  classes (including all of custom-3). The decoder rejects all of them; xcrysim runs each one through the new
  assembler directive `.insn 0x...` and gets a precise ILLEGAL trap with `xcry_epc` at the bad word.
- `.insn` of an assigned word gives exactly the instruction its mnemonic gives (same word, same operands).
- Still open: whether non-zero bits in fields an instruction does not use (for example rs1 of SEM.SIGNAL) are
  ILLEGAL or ignored. The decoder ignores them today. To decide before 1.0, together with the RTL decoder.

## 4. Reference

`XCRY_REFERENCA.md` (from `gen_ref.py`) now lists all CSRs, the version, the tile profile and the extensions.
PDF: `isa/pdf/CRYODYNE_K1-22rD-48_Xcry_ISA_v0.4.0.pdf` (appendix E: version policy, profile T1, measured free codes).

## 5. Other

Open questions added to `DECISIONS.md` on 12 December are numbered Q-024 and Q-025, because Q-022 (SerDes area
next to LPDDR5X) and Q-023 (expert imbalance) already exist in the ISA specification PDFs since 0.3.
