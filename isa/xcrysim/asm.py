"""Asembler za Xcry + podskup RV32IMF koji koriste primeri.

Sintaksa:
  .equ IME, izraz          konstanta (izraz u Python sintaksi, sa ranijim konstantama)
  oznaka:                  labela
  # komentar
  DMA.2D td2, td1, s=1, w=3    asinhrona instrukcija: s = semafor koji javlja, w = semafor koji ceka
  SEM.WAIT sem3            semafori se pisu kao sem0..sem31 (0.3.2; w= samo sem0..sem15)
  TD.SET td0, a0, rows     polja deskriptora po imenu (base, basehi, rows, cols, stride, dt, layout, scaleoff)

Xcry instrukcije se pretvaraju u 32-bitne reci po isa/xcry.yaml (provera kodiranja).
Osnovne RV32 instrukcije se ovde ne kodiraju: simulator ih izvrsava direktno.
"""
import re
from dataclasses import dataclass, field
from . import isa_def

_, TABLE = isa_def.load()
YAML, _ = isa_def.load()
TD_FIELDS = {v["name"]: k for k, v in YAML["td_fields"].items()}

ABI = {"zero": 0, "ra": 1, "sp": 2, "gp": 3, "tp": 4, "t0": 5, "t1": 6, "t2": 7, "s0": 8, "fp": 8, "s1": 9,
       **{f"a{i}": 10 + i for i in range(8)}, **{f"s{i}": 16 + i for i in range(2, 12)},
       "t3": 28, "t4": 29, "t5": 30, "t6": 31}

RV_R = {"add", "sub", "mul", "mulh", "mulhsu", "mulhu", "and", "or", "xor", "sll", "srl", "sra", "slt", "sltu", "div", "divu", "rem", "remu"}
RV_I = {"addi", "andi", "ori", "xori", "slli", "srli", "srai", "slti", "sltiu"}
RV_B = {"beq", "bne", "blt", "bge", "bltu", "bgeu"}
RV_F3 = {"fadd.s", "fsub.s", "fmul.s", "fdiv.s", "fmax.s", "fmin.s"}
RV_FC = {"flt.s", "fle.s", "feq.s"}


class AsmError(Exception):
    pass


@dataclass
class Instr:
    op: str                 # mnemonik (RV malim slovima, Xcry velikim)
    args: dict
    line: int
    text: str
    xcry: bool = False
    word: int = None
    idef: object = None


def _xreg(t):
    t = t.strip()
    if t in ABI:
        return ABI[t]
    m = re.fullmatch(r"x(\d+)", t)
    if m and int(m.group(1)) < 32:
        return int(m.group(1))
    raise AsmError(f"ocekivan x registar, dobijeno '{t}'")


def _reg(t, prefix, n):
    m = re.fullmatch(prefix + r"(\d+)", t.strip())
    if not m or int(m.group(1)) >= n:
        raise AsmError(f"ocekivan {prefix}0..{prefix}{n - 1}, dobijeno '{t}'")
    return int(m.group(1))


def _imm(t, consts):
    try:
        return int(eval(t, {"__builtins__": {}}, dict(consts)))
    except Exception as e:
        raise AsmError(f"ne mogu da izracunam '{t}': {e}")


def _fimm(t, consts):
    return float(eval(t, {"__builtins__": {}, "sqrt": lambda v: v ** 0.5}, dict(consts)))


def _split(s):
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "," and depth == 0:
            out.append(cur.strip()); cur = ""
            continue
        depth += ch == "("
        depth -= ch == ")"
        cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def assemble(src, consts=None):
    consts = dict(consts or {})
    lines = src.splitlines()
    prog, labels = [], {}
    # prvi prolaz: labele i konstante
    for ln, raw in enumerate(lines, 1):
        s = raw.split("#")[0].strip()
        if not s:
            continue
        while re.match(r"^[A-Za-z_]\w*:", s):
            name, s = s.split(":", 1)
            labels[name] = len(prog)
            s = s.strip()
        if not s:
            continue
        if s.startswith(".equ"):
            name, expr = [p.strip() for p in s[4:].split(",", 1)]
            consts[name] = _imm(expr, consts)
            continue
        prog.append((ln, s, raw.strip()))
    out = []
    for ln, s, raw in prog:
        parts = s.split(None, 1)
        mn, rest = parts[0], (parts[1] if len(parts) > 1 else "")
        ops = _split(rest)
        try:
            out.append(_one(mn, ops, consts, labels, ln, raw))
        except AsmError as e:
            raise AsmError(f"red {ln}: {raw}\n  {e}")
    return out, labels


def _one(mn, ops, consts, labels, ln, raw):
    if mn.lower() == ".insn":                     # 0.4 (P-009): sirova 32-bitna rec u custom-0..3
        return _insn(_imm(ops[0], consts), ln, raw)
    up = mn.upper()
    if up in TABLE:
        return _xcry(TABLE[up], ops, consts, ln, raw)
    m = mn.lower()
    a = {}
    if m in RV_R:
        a = dict(rd=_xreg(ops[0]), rs1=_xreg(ops[1]), rs2=_xreg(ops[2]))
    elif m in RV_I:
        a = dict(rd=_xreg(ops[0]), rs1=_xreg(ops[1]), imm=_imm(ops[2], consts))
    elif m in ("li", "lui"):
        a = dict(rd=_xreg(ops[0]), imm=_imm(ops[1], consts))
        if m == "lui":
            a["imm"] <<= 12
            m = "li"
    elif m == "mv":
        a = dict(rd=_xreg(ops[0]), rs1=_xreg(ops[1]))
    elif m in ("lw", "sw", "flw", "fsw", "lb", "lh", "lbu", "lhu", "sb", "sh"):   # 0.4.2: bajt i poluvec
        mm = re.fullmatch(r"(.*)\((\w+)\)", ops[1])
        if not mm:
            raise AsmError("ocekivano pomeraj(reg)")
        r = _reg(ops[0], "f", 32) if m[0] == "f" else _xreg(ops[0])
        a = dict(r=r, off=_imm(mm.group(1) or "0", consts), rs1=_xreg(mm.group(2)))
    elif m in RV_B:
        a = dict(rs1=_xreg(ops[0]), rs2=_xreg(ops[1]), target=_label(ops[2], labels))
    elif m in ("beqz", "bnez"):
        a = dict(rs1=_xreg(ops[0]), target=_label(ops[1], labels))
    elif m == "j":
        a = dict(target=_label(ops[0], labels))
    elif m in RV_F3:
        a = dict(rd=_reg(ops[0], "f", 32), rs1=_reg(ops[1], "f", 32), rs2=_reg(ops[2], "f", 32))
    elif m in RV_FC:
        a = dict(rd=_xreg(ops[0]), rs1=_reg(ops[1], "f", 32), rs2=_reg(ops[2], "f", 32))
    elif m in ("fmv.s", "fsqrt.s", "fexp.s"):
        a = dict(rd=_reg(ops[0], "f", 32), rs1=_reg(ops[1], "f", 32))
    elif m == "fcvt.s.w":
        a = dict(rd=_reg(ops[0], "f", 32), rs1=_xreg(ops[1]))
    elif m == "fcvt.w.s":
        a = dict(rd=_xreg(ops[0]), rs1=_reg(ops[1], "f", 32))
    elif m == "fli":   # pseudo: u pravom kodu lui + fmv.w.x
        a = dict(rd=_reg(ops[0], "f", 32), val=_fimm(ops[1], consts))
    elif m in ("nop", "wfi", "ecall", "ebreak"):
        a = {}
    elif m == "fence":                            # 0.4.2: operandi (iorw, iorw) se prihvataju i zanemaruju
        a = {}
    elif m == "auipc":                            # 0.4.2: rd = adresa ove instrukcije + (imm << 12)
        a = dict(rd=_xreg(ops[0]), imm=(_imm(ops[1], consts) & 0xFFFFF) << 12)
    elif m == "jal":                              # 0.4.2: "jal oznaka" (rd = ra) ili "jal rd, oznaka"
        a = dict(rd=1, target=_label(ops[0], labels)) if len(ops) == 1 else \
            dict(rd=_xreg(ops[0]), target=_label(ops[1], labels))
    elif m == "jalr":                             # 0.4.2: "jalr rs1", "jalr rd, off(rs1)" ili "jalr rd, rs1, off"
        if len(ops) == 1:
            a = dict(rd=1, rs1=_xreg(ops[0]), off=0)
        elif len(ops) == 3:
            a = dict(rd=_xreg(ops[0]), rs1=_xreg(ops[1]), off=_imm(ops[2], consts))
        else:
            mm = re.fullmatch(r"(.*)\((\w+)\)", ops[1])
            if not mm:
                raise AsmError("ocekivano jalr rd, pomeraj(reg)")
            a = dict(rd=_xreg(ops[0]), rs1=_xreg(mm.group(2)), off=_imm(mm.group(1) or "0", consts))
    elif m == "ret":
        m, a = "jalr", dict(rd=0, rs1=1, off=0)
    elif m == "csrw":       # 0.3.2: csrw csr, rs1
        a = dict(csr=_csr(ops[0]), rs1=_xreg(ops[1]))
    elif m == "csrr":       # 0.3.2: csrr rd, csr
        a = dict(rd=_xreg(ops[0]), csr=_csr(ops[1]))
    else:
        raise AsmError(f"nepoznata instrukcija '{mn}'")
    return Instr(op=m, args=a, line=ln, text=raw)


def _label(t, labels):
    if t not in labels:
        raise AsmError(f"nepoznata labela '{t}'")
    return labels[t]


def _xcry(d, ops, consts, ln, raw):
    kw = {}
    pos = []
    for o in ops:
        if re.fullmatch(r"[sw]=.*", o):
            k, v = o.split("=", 1)
            kw[k] = _sem(v) if v.strip().startswith("sem") else _imm(v, consts)
        else:
            pos.append(o)
    if len(pos) != len(d.operands):
        raise AsmError(f"{d.name} ocekuje {len(d.operands)} operanda ({', '.join(k for k, _ in d.operands)})")
    fields, args = {}, {}
    for (kind, fld), tok in zip(d.operands, pos):
        if kind == "x":
            v = _xreg(tok)
        elif kind == "f":
            v = _reg(tok, "f", 32)
        elif kind == "v":
            v = _reg(tok, "v", 32)
        elif kind.startswith("td"):
            v = _reg(tok, "td", 8)
        elif kind == "acc":
            v = _reg(tok, "acc", 8)      # 0.3.1: acc0..acc7 = accumulator (n & 1), first row 64 * (n >> 1)
        elif kind == "field":
            if tok not in TD_FIELDS:
                raise AsmError(f"nepoznato polje deskriptora '{tok}'")
            v = TD_FIELDS[tok]
        elif kind == "sem":
            v = _sem(tok)
        else:
            raise AsmError(f"nepoznata vrsta operanda {kind}")
        fields[fld] = v
        args[kind] = v
    if d.fmt == "A":
        fields["w"], fields["s"] = kw.get("w", 0), kw.get("s", 0)
        if not (0 <= fields["w"] < 16 and 0 <= fields["s"] < 32):
            raise AsmError("0.3.2: w is sem0..sem15 (4-bit field), s is sem0..sem31")
        args["w"], args["s"] = fields["w"], fields["s"]
    elif kw:
        raise AsmError(f"{d.name} je sinhrona i nema s=/w=")
    word = isa_def.encode(d, fields)
    return Instr(op=d.name, args=dict(args, _f=fields), line=ln, text=raw, xcry=True, word=word, idef=d)


def _insn(word, ln, raw):
    """0.4: `.insn 0x...` ubacuje sirovu rec. Poznata rec postaje ista instrukcija kao iz mnemonika;
    nepoznata u custom-0..3 postaje 'illegal', koju simulator prijavljuje kao izuzetak ILLEGAL (P-009, P6)."""
    if not 0 <= word < 1 << 32:
        raise AsmError(".insn: rec mora da stane u 32 bita")
    if word & 0x7F not in isa_def.custom_opcodes(YAML):
        raise AsmError(".insn: samo prostori custom-0..3 (osnovne RV32 instrukcije se ne dekodiraju)")
    try:
        d, fields = isa_def.decode(word, TABLE)
    except ValueError:
        return Instr(op="illegal", args=dict(word=word), line=ln, text=raw)
    args = {kind: fields[fld] for kind, fld in d.operands}
    if d.fmt == "A":
        args["w"], args["s"] = fields["w"], fields["s"]
    f = {fld: fields[fld] for _, fld in d.operands}        # isto kao iz mnemonika: samo polja operanada (+ w, s)
    if d.fmt == "A":
        f["w"], f["s"] = fields["w"], fields["s"]
    return Instr(op=d.name, args=dict(args, _f=f), line=ln, text=raw, xcry=True, word=word, idef=d)


def _csr(t):
    t = t.strip()
    if t in YAML["csr"]:
        return t
    for k, v in YAML["csr"].items():
        if str(v.get("addr")) == t or hex(v.get("addr", -1)) == t.lower():
            return k
    raise AsmError(f"nepoznat CSR '{t}'")


def _sem(t):
    return _reg(t.strip(), "sem", 32)      # 0.3.2: 32 semaphores per tile
