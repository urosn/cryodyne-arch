"""Machine code for the tile core (task 20i): RV32IM + F subset + Xcry, from xcrysim's assembler output.

xcrysim executes RV32 instructions directly (asm.py does not encode them); this module encodes every instruction
of an assembled program into 32-bit words, expands the pseudo instructions (li, mv, j, beqz / bnez, nop, fli,
csrr / csrw, fmv.s) and maps xcrysim's branch targets (instruction indices) to byte offsets.
fli f, v uses a scratch x register that the program does not use: lui + addi + fmv.w.x.
"""
import re
import struct

import numpy as np

OPS = dict(lui=0x37, auipc=0x17, jal=0x6F, jalr=0x67, br=0x63, load=0x03, store=0x23, opimm=0x13, op=0x33,
           fload=0x07, fstore=0x27, opfp=0x53, system=0x73)
F3 = dict(add=0, sub=0, sll=1, slt=2, sltu=3, xor=4, srl=5, sra=5, **{"or": 6, "and": 7},
          mul=0, mulh=1, mulhsu=2, mulhu=3, div=4, divu=5, rem=6, remu=7)
BR = dict(beq=0, bne=1, blt=4, bge=5, bltu=6, bgeu=7)
IMM = dict(addi=0, slti=2, sltiu=3, xori=4, ori=6, andi=7, slli=1, srli=5, srai=5)
LD = dict(lb=0, lh=1, lw=2, lbu=4, lhu=5)       # 0.4.2
SD = dict(sb=0, sh=1, sw=2)
CSR = None


def _r(f7, rs2, rs1, f3, rd, op):
    return (f7 << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op


def _i(imm, rs1, f3, rd, op):
    return ((imm & 0xFFF) << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op


def _s(imm, rs2, rs1, f3, op):
    imm &= 0xFFF
    return ((imm >> 5) << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | ((imm & 31) << 7) | op


def _b(off, rs2, rs1, f3):
    o = off & 0x1FFF
    return (((o >> 12) & 1) << 31) | (((o >> 5) & 63) << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | \
           (((o >> 1) & 15) << 8) | (((o >> 11) & 1) << 7) | OPS["br"]


def _j(off, rd):
    o = off & 0x1FFFFF
    return (((o >> 20) & 1) << 31) | (((o >> 1) & 0x3FF) << 21) | (((o >> 11) & 1) << 20) | \
           (((o >> 12) & 0xFF) << 12) | (rd << 7) | OPS["jal"]


def _li(rd, v):
    v &= 0xFFFFFFFF
    sv = v - (1 << 32) if v & 0x80000000 else v
    if -2048 <= sv < 2048:
        return [_i(sv, 0, 0, rd, OPS["opimm"])]
    lo = sv & 0xFFF
    lo = lo - 4096 if lo & 0x800 else lo
    hi = ((v - lo) >> 12) & 0xFFFFF
    out = [(hi << 12) | (rd << 7) | OPS["lui"]]
    if lo:
        out.append(_i(lo, rd, 0, rd, OPS["opimm"]))
    return out


def _regs_used(prog):
    used = set()
    for ins in prog:
        for k, v in ins.args.items():
            if k in ("rd", "rs1", "rs2", "r") and isinstance(v, int) and not ins.op.startswith(("f",)):
                used.add(v)
        if ins.xcry:
            for kind, v in ins.args.items():
                if kind == "x":
                    used.add(v)
            f = ins.args.get("_f", {})
            for (kind, fld) in ins.idef.operands:
                if kind == "x":
                    used.add(f[fld])
    return used


def encode(prog):
    """prog: list of xcrysim asm.Instr. Returns (words, index -> byte address)."""
    global CSR
    if CSR is None:
        from xcrysim import asm
        CSR = {k: v["addr"] for k, v in asm.YAML["csr"].items()}
    used = _regs_used(prog)
    scratch = next(r for r in range(31, 0, -1) if r not in used)
    # sizes first (li depends only on the value)
    def words(ins, here, addr):
        op, a = ins.op, ins.args
        if ins.xcry:
            return [ins.word]
        if op == "illegal":                                   # 0.4.2: .insn of an unassigned word (P6 tests)
            return [a["word"]]
        if op == "li":
            return _li(a["rd"], a["imm"])
        if op == "fli":
            bits = int(np.float32(a["val"]).view(np.uint32))
            return _li(scratch, bits) + [_r(0x78, 0, scratch, 0, a["rd"], OPS["opfp"])]
        if op == "mv":
            return [_i(0, a["rs1"], 0, a["rd"], OPS["opimm"])]
        if op == "nop":
            return [_i(0, 0, 0, 0, OPS["opimm"])]
        if op == "wfi":
            return [0x10500073]
        if op in ("add", "sub", "and", "or", "xor", "sll", "srl", "sra", "slt", "sltu"):
            f7 = 0x20 if op in ("sub", "sra") else 0
            return [_r(f7, a["rs2"], a["rs1"], F3[op], a["rd"], OPS["op"])]
        if op in ("mul", "mulh", "mulhsu", "mulhu", "div", "divu", "rem", "remu"):
            return [_r(1, a["rs2"], a["rs1"], F3[op], a["rd"], OPS["op"])]
        if op in IMM:
            im = a["imm"]
            if op in ("slli", "srli", "srai"):
                im = (im & 31) | (0x400 if op == "srai" else 0)
            return [_i(im, a["rs1"], IMM[op], a["rd"], OPS["opimm"])]
        if op in LD or op == "flw":
            return [_i(a["off"], a["rs1"], LD.get(op, 2), a["r"], OPS["load"] if op != "flw" else OPS["fload"])]
        if op in SD or op == "fsw":
            return [_s(a["off"], a["r"], a["rs1"], SD.get(op, 2), OPS["store"] if op != "fsw" else OPS["fstore"])]
        if op == "auipc":                                     # 0.4.2
            return [(a["imm"] & 0xFFFFF000) | (a["rd"] << 7) | OPS["auipc"]]
        if op == "jal":
            return [_j(addr[a["target"]] - here, a["rd"])]
        if op == "jalr":
            return [_i(a["off"], a["rs1"], 0, a["rd"], OPS["jalr"])]
        if op == "fence":
            return [0x0FF0000F]                               # fence iorw, iorw
        if op == "ecall":
            return [0x00000073]
        if op == "ebreak":
            return [0x00100073]
        if op in BR:
            return [_b(addr[a["target"]] - here, a["rs2"], a["rs1"], BR[op])]
        if op in ("beqz", "bnez"):
            return [_b(addr[a["target"]] - here, 0, a["rs1"], 0 if op == "beqz" else 1)]
        if op == "j":
            return [_j(addr[a["target"]] - here, 0)]
        fp = {"fadd.s": (0x00, 0), "fsub.s": (0x04, 0), "fmul.s": (0x08, 0), "fdiv.s": (0x0C, 0),
              "fmin.s": (0x14, 0), "fmax.s": (0x14, 1), "fle.s": (0x50, 0), "flt.s": (0x50, 1), "feq.s": (0x50, 2)}
        if op in fp:
            f7, f3 = fp[op]
            return [_r(f7, a["rs2"], a["rs1"], f3, a["rd"], OPS["opfp"])]
        if op == "fmv.s":
            return [_r(0x10, a["rs1"], a["rs1"], 0, a["rd"], OPS["opfp"])]
        if op == "fcvt.s.w":
            return [_r(0x68, 0, a["rs1"], 0, a["rd"], OPS["opfp"])]
        if op == "fcvt.w.s":
            return [_r(0x60, 0, a["rs1"], 0, a["rd"], OPS["opfp"])]
        if op == "csrw":
            return [_i(CSR[a["csr"]], a["rs1"], 1, 0, OPS["system"])]
        if op == "csrr":
            return [_i(CSR[a["csr"]], 0, 2, a["rd"], OPS["system"])]
        raise ValueError(f"not encodable: {ins.text}")
    # pass 1: sizes with placeholder addresses (branches are always one word)
    addr, here = {}, 0
    dummy = {i: 0 for i in range(len(prog) + 1)}
    for k, ins in enumerate(prog):
        addr[k] = here
        here += 4 * len(words(ins, 0, dummy))
    addr[len(prog)] = here
    out = []
    for k, ins in enumerate(prog):
        out += words(ins, addr[k], addr)
    return out, addr
