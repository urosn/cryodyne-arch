"""Ucitava isa/xcry.yaml i daje tabelu instrukcija, kodiranje i dekodiranje."""
import os
from dataclasses import dataclass, field
import yaml

YAML_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "xcry.yaml")


@dataclass
class InstrDef:
    name: str            # mnemonik u asembleru (MX.* se razvija u MX0.* i MX1.*)
    opcode: int
    funct3: int
    fmt: str             # A, R ili I
    code: int            # op (A), funct7 (R) ili sub (I)
    operands: list       # [(vrsta, polje)], npr. [("td_dst", "rs2"), ("td_src", "rs1")]
    sync: bool
    unit: str = ""
    pseudo: str = ""
    array: int = -1      # za MX: 0 ili 1
    base: str = ""       # ime iz YAML-a (MX.MM za MX0.MM)
    ext: str = ""        # 0.4.3: imenovano prosirenje (Xcry_Z*) bez kog je instrukcija ILLEGAL; "" = osnovni skup


def _parse_operands(s):
    out = []
    for part in [p.strip() for p in s.split(",") if p.strip()]:
        kind, fld = part[:-1].split("(")
        out.append((kind.strip(), fld.strip()))
    return out


def load(path=YAML_PATH):
    with open(path, encoding="utf8") as f:
        y = yaml.safe_load(f)
    ops = y["opcodes"]
    table = {}
    for d in y["instructions"]:
        fmt = d["format"]
        code = {"A": d.get("op"), "R": d.get("funct7"), "I": d.get("sub")}[fmt]
        f3s = d["funct3"] if isinstance(d["funct3"], list) else [d["funct3"]]
        for i, f3 in enumerate(f3s):
            name = d["name"]
            if len(f3s) > 1:  # MX.xxx -> MX0.xxx / MX1.xxx
                name = name.replace("MX.", f"MX{i}.")
            table[name] = InstrDef(name=name, opcode=ops[d["opcode"]], funct3=f3, fmt=fmt, code=code,
                                   operands=_parse_operands(d.get("operands", "")),
                                   sync=bool(d.get("sync", False)), unit=d.get("unit", ""),
                                   pseudo=d.get("pseudo", ""), array=i if len(f3s) > 1 else -1, base=d["name"],
                                   ext=d.get("ext", ""))
    exts = y.get("extensions") or {}
    for d in table.values():
        if d.ext and d.ext not in exts:
            raise ValueError(f"{d.name}: prosirenje {d.ext} nije u odeljku extensions")
    for r, rv in (y.get("revisions") or {}).items():
        for e in rv.get("extensions") or []:
            if e not in exts:
                raise ValueError(f"revizija {r}: nepoznato prosirenje {e}")
            for q in exts[e].get("requires") or []:
                if q not in rv["extensions"]:
                    raise ValueError(f"revizija {r}: {e} trazi {q}")
    return y, table


def _put(word, hi, lo, val):
    width = hi - lo + 1
    if val < 0 or val >= (1 << width):
        raise ValueError(f"vrednost {val} ne staje u bitove [{hi}:{lo}]")
    return word | (val << lo)


def encode(idef, fields):
    """fields: dict rs1/rs2/rd/arg/w/s -> broj. Vraca 32-bitnu rec."""
    w = 0
    w = _put(w, 6, 0, idef.opcode)
    w = _put(w, 14, 12, idef.funct3)
    if idef.fmt == "A":
        w = _put(w, 31, 29, idef.code)
        w = _put(w, 28, 25, fields.get("w", 0))
        w = _put(w, 24, 20, fields.get("rs2", 0))
        w = _put(w, 19, 15, fields.get("rs1", 0))
        w = _put(w, 11, 7, fields.get("s", 0))
    elif idef.fmt == "R":
        w = _put(w, 31, 25, idef.code)
        w = _put(w, 24, 20, fields.get("rs2", 0))
        w = _put(w, 19, 15, fields.get("rs1", 0))
        w = _put(w, 11, 7, fields.get("rd", 0))
    else:
        w = _put(w, 31, 28, idef.code)
        w = _put(w, 27, 20, fields.get("arg", 0))
        w = _put(w, 19, 15, fields.get("rs1", 0))
        w = _put(w, 11, 7, fields.get("rd", 0))
    return w


def _get(word, hi, lo):
    return (word >> lo) & ((1 << (hi - lo + 1)) - 1)


def decode(word, table):
    opc, f3 = _get(word, 6, 0), _get(word, 14, 12)
    for d in table.values():
        if d.opcode != opc or d.funct3 != f3:
            continue
        if d.fmt == "A" and _get(word, 31, 29) == d.code:
            return d, {"w": _get(word, 28, 25), "rs2": _get(word, 24, 20), "rs1": _get(word, 19, 15), "s": _get(word, 11, 7)}
        if d.fmt == "R" and _get(word, 31, 25) == d.code:
            return d, {"rs2": _get(word, 24, 20), "rs1": _get(word, 19, 15), "rd": _get(word, 11, 7)}
        if d.fmt == "I" and _get(word, 31, 28) == d.code:
            return d, {"arg": _get(word, 27, 20), "rs1": _get(word, 19, 15), "rd": _get(word, 11, 7)}
    raise ValueError(f"nepoznata instrukcija 0x{word:08x}")


def check_unique(table):
    """Svaka kombinacija (opcode, funct3, kod) mora biti jedinstvena."""
    seen = {}
    for d in table.values():
        k = (d.opcode, d.funct3, d.fmt, d.code)
        if k in seen:
            raise ValueError(f"isti kod za {seen[k]} i {d.name}")
        seen[k] = d.name
    # u jednoj klasi ne smeju se mesati formati (dekoder ih ne bi razlikovao)
    cls = {}
    for d in table.values():
        cls.setdefault((d.opcode, d.funct3), set()).add(d.fmt)
    bad = {k: v for k, v in cls.items() if len(v) > 1}
    if bad:
        raise ValueError(f"klasa sa vise formata: {bad}")
    return True


# ---------------------------------------------------------------- 0.4 (P-009)
def revision_extensions(y, rev):
    """0.4.3: skup imena prosirenja koja ima revizija cipa rev (odeljak revisions); nepoznata revizija je greska."""
    revs = y.get("revisions") or {}
    if rev not in revs:
        raise ValueError(f"nepoznata revizija {rev!r}; postoje {sorted(revs)}")
    return frozenset(revs[rev].get("extensions") or [])


def isa_csr_value(y, rev=None):
    """xcry_isa: [7:0] sporedna verzija, [15:8] glavna, [31:16] bitovi prosirenja.
    rev = None: svi bitovi odeljka extensions (stari oblik, 0.4.0); 0.4.3: rev = "D" / "E" daje vrednost tog cipa."""
    major, minor = (int(v) for v in str(y["version"]).split(".")[:2])
    ext = 0
    names = None if rev is None else revision_extensions(y, rev)
    for name, e in (y.get("extensions") or {}).items():
        if names is not None and name not in names:
            continue
        ext |= 1 << int(e["bit"])
    if ext >> 16:
        raise ValueError("bit prosirenja izvan [15:0]")
    return (minor & 0xFF) | (major & 0xFF) << 8 | ext << 16


def tprof_value(y, name="T1"):
    """xcry_tprof: oznaka profila polja."""
    return int(y["tile_profile"][name]["id"])


def custom_opcodes(y):
    return {v: k for k, v in y["opcodes"].items()}


def is_assigned(word, table):
    try:
        decode(word, table)
        return True
    except ValueError:
        return False
