# Xcry ISA 0.4.2: changes

17 December 2026. Completes the RV32I base of the tile core (Q-031). All tests pass
(`python3 -m pytest isa/tests`: 148 passed, 4 skipped; with `XCRY_SLOW=1` the RTL chip tests also pass, ~3.5 min).

## 1. The rest of RV32I

The tile core is specified as RV32IMF; until 0.4.1 the subset lacked twelve RV32I instructions, so a standard compiler
(GCC, LLVM with `-march=rv32im`) could emit code the core did not run. Now in xcrysim, the encoder and the RTL core:

| Instruction | xcrysim | RTL core (`rtl/xcry_core.v`) |
| --- | --- | --- |
| `sltiu` | new | already decoded |
| `lb`, `lh`, `lbu`, `lhu` | new | new: width and sign extension (`lf3`); before, every load was a word load |
| `sb`, `sh` | new | new: byte enables 1 / 3; before, every store wrote 4 bytes |
| `auipc`, `jal`, `jalr` (+ `ret`) | new | already decoded |
| `fence` | new (no-op) | new (no-op; was ILLEGAL) |
| `ecall`, `ebreak` | new | new |

Notes:

- **Byte addresses.** xcrysim counts instructions, the core counts bytes (`li` and `fli` can be two words). `auipc`,
  `jal` and `jalr` in xcrysim now use the encoder's address map (`rtl/xcry_enc.py`), so link values and jump targets
  are the same bytes as in the RTL. A `jalr` to an address where no instruction starts traps ALIGN.
- **`fence`** orders only the core's own memory accesses, which are already in order. It does **not** wait for Xcry
  orders: that is still `FENCE.ACC` and semaphores.
- **Misaligned loads and stores** (`lh` / `lhu` / `sh` at an odd address, `lw` / `sw` / `flw` / `fsw` not on 4 bytes)
  trap ALIGN (0x04) in both models. RISC-V allows this choice; before, xcrysim accepted them and the RTL could read
  across a 64-byte line.
- **New trap codes:** ECALL 0x0B and EBREAK 0x0C (precise core exceptions; the host handles them).

## 2. RTL fixes found on the way

- **Trap PC.** A trap raised while executing an instruction reported the next PC (pc + 4) instead of the issue PC that
  the spec gives in `xcry_epc`. The `trap` task now keeps `pc`.
- **VPU trap code.** The core turned every VPU trap into SHAPE (0x05); an unassigned VPU funct7 (ILLEGAL since 0.4.1)
  therefore showed as SHAPE. The tile now passes the VPU's code to the core (`v_trap_code`).
- **Encoder:** `.insn` of an unassigned word is encoded as that word (needed to test P6 on the RTL).

## 3. Tests (`tests/test_rv32im_conformance.py`)

- loads / stores of every width with sign extension, `sltiu` with negative immediates, `auipc`, `jal`, `jalr`, `ret`
  and `fence` against hand-computed values and the encoder's addresses;
- misaligned access, `ecall`, `ebreak` trap codes in xcrysim;
- with `XCRY_SLOW=1`: the same program on the RTL chip compared with xcrysim byte for byte, and trap code plus issue PC
  on the RTL for ECALL, ALIGN and an unassigned VPU word.

## What is still open (Q-031)

xcrysim still runs assembler text, not binary code, so the official riscv-arch-test cannot run yet. The core also has
no CSRs of the RISC-V privileged spec (`mstatus`, `mtvec`, ...): traps halt the tile and the host takes over (spec
section 8). For a bare-metal kernel compiled by GCC / LLVM that is enough; for an OS it is not.

## Version

`version: 0.4.2` in `xcry.yaml`; `xcry_isa` still reads 0x00000004.
