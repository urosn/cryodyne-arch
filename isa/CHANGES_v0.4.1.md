# Xcry ISA 0.4.1: changes

16 December 2026. Follow-up to Q-030 (JEPA world models, `step2/Q030_JEPA_WM.md` on branch `claude/q030-jepa-wm`).
All tests pass (`python3 -m pytest isa/tests`: 139 passed, 2 skipped; the RTL chip conformance test runs with
`XCRY_SLOW=1`, ~2.5 min, and passed).

## 1. RV32M high multiplies: MULH, MULHSU, MULHU (bug fix, not an extension)

The tile core is specified as RV32IMF. The M extension always includes `mulh`, `mulhsu` and `mulhu` (upper 32 bits
of the 64-bit product). Until now xcrysim did not know them and the RTL core (`rtl/xcry_core.v`) trapped ILLEGAL on
funct3 = 1, 2, 3. Standard compilers emit `mulhu` for division by a constant, 64-bit multiplies and hashes, so a C
program compiled with `-march=rv32im` could trap. Now: xcrysim (`asm.py`, `machine.py`), the encoder
(`rtl/xcry_enc.py`) and the RTL core (three 64-bit products, upper halves) implement all three. No area to speak of:
the core already has a 32 × 32 multiplier.

## 2. Exact signed DIV / REM in xcrysim (bug fix)

`div` was `int(x1 / x2)` and `rem` was `math.fmod`, both in double precision. Both are exact integer operations now
(quotient rounded toward zero, remainder with the sign of the dividend, INT_MIN / -1 and division by zero as RISC-V
specifies). The conformance test covers it.

## 3. VABS (custom-1, funct3 0, funct7 6)

`v[rd] = |v[rs1]|`: clears the sign bit, also for -0, infinities and NaN (payload kept). Before it, |x| took two
operations (`VMUL.F` by -1, `VMAX`); the L1 energy of JEPA planning, absmax scales and clipping use it. One gate per
bit in the VPU lane. In xcrysim, `xcry.yaml`, the reference (`XCRY_REFERENCA.md`, 59 instructions) and the RTL lane
(`rtl/xcry_vpu.v`, checked by `rtl/cosim_units.vpu_case`). Free codes in the used classes: 389 (was 390).

## 4. RTL VPU: unknown funct7 traps ILLEGAL (P6)

The RTL VPU wrote 0 for an unknown elementwise funct7 instead of trapping. It now raises ILLEGAL, as xcrysim does.

## 5. Conformance test (`tests/test_rv32im_conformance.py`)

After riscv-arch-test: one loop over an operand table (edge values and random) runs all 18 R-type RV32I / RV32M
instructions; xcrysim is checked against a golden model written from the RISC-V specification, and the RTL chip
against xcrysim from the same machine words. The official riscv-arch-test cannot run yet: xcrysim does not execute
binary code, and the RV32I subset lacks `sltiu`, `lb`, `lh`, `lbu`, `lhu`, `sb`, `sh`, `auipc`, `jal`, `jalr`, `fence`
and `ecall` (`test_known_rv32i_gaps` lists them; Q-031).

## Version

`version: 0.4.1` in `xcry.yaml`. `xcry_isa` still reads 0x00000004 (major.minor = 0.4; P-009, P1).
