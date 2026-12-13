"""Q-027: korak dekodiranja jednog globalnog sloja atencije nad poljem fiksne veličine (P-012).

Jedan agent, jedan sloj, jedna KV glava sa G upitnih glava (GQA). Polje ima N stavki (podrazumevano 1024 = 16 komada
po 64), d = 128, ključevi i vrednosti u FP8 u LPDDR5X. Svaka stavka ima masu (broj spojenih tokena) i poziciju u okviru.

Korak, po komadu od 64 stavke:
  DMA K i V iz LPDDR5X (dvostruki bafer)  ->  [RoPE na VPU-u: cos/sin sakupljeni po poziciji iz tabele u SRAM-u]
  ->  MX0: S = Q K^T (dve polovine d), epilog: skala, bias = log(masa), online softmax -> P (FP8)
  ->  MX1: O = O * alfa + P V (dve polovine d u acc0 / acc1)
posle poslednjeg komada: O / l (BF16), pa spajanje novog tokena u najsličniju stavku (argmax sličnosti,
DMA.GATHER reda, težinska sredina na VPU-u, DMA.SCATTER nazad, masa + 1).

Varijante (šta košta sažimanje):
  V0  samo atencija nad poljem sa bias = log(masa); bez spajanja i bez RoPE-a ključeva (donja granica)
  V1  + spajanje; ključevi u polju već rotirani (pozicije se ne menjaju pojedinačno, ili Xcry_Zkvrot),
      sličnost novog ključa računa MX0 nad istim težinama (dodatni red, bez LDW)
  V2  + RoPE ključeva na VPU-u (pozicija po ključu) + sličnost na MX0 nad sirovim ključevima (dodatni par LDW)
  V3  + RoPE i sličnost, oboje na VPU-u (naivno)
  V2Z kao V2, ali RoPE radi DMA (Xcry_Zkvrot): sirovi ključ stiže iz LPDDR5X jednom, a DMA ga upisuje i u bafer
      rotiranih ključeva (kopija SRAM -> SRAM; sama rotacija se ne računa, pa je ovo samo vremenski model:
      niz ovde vidi nerotirane ključeve, a referenca to i proverava); sin/cos ne idu kroz DMA.GATHER

    python3 examples/field_decode.py            # tabela: varijante x agenata po polju
"""
import os
import sys
import math
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import xcrysim as X                                   # noqa: E402
from xcrysim import fp                                # noqa: E402

D, G, CH = 128, 8, 64
FRAME = 1072                     # pozicije 0 .. 1071 (okvir iz rada za Gemma 4 E2B)
SCALE = 1.0 / math.sqrt(D)
F8, B16, F32, U32 = fp.FP8E4M3, fp.BF16, fp.FP32, fp.U32
VARIANTS = ("V0", "V1", "V2", "V2Z", "V3")

# ---------------------------------------------------------------- raspored SRAM-a polja
A_DESC = 0x000000                # tabela deskriptora (TD.LD)
A_COS, A_SIN = 0x020000, 0x042000              # FRAME x 64 BF16
A_KRAW, A_KR, A_V = 0x064000, 0x068000, 0x06C000   # po 2 x 8 KB
A_CS, A_SN = 0x070000, 0x074000                # po 2 x 8 KB (64 x 64 BF16)
A_PB = 0x078000                                # P, G x 64 FP8
A_MF, A_LT = 0x07C000, 0x07E000                # tabele n -> float(n), log(n)
A_AG, AG_SZ = 0x080000, 0x8000                 # oblast agenta
NTAB = 2048
# pomeraji unutar oblasti agenta
O_Q, O_QR, O_QCS, O_QSN = 0x0000, 0x1000, 0x1400, 0x1500
O_KN, O_VN, O_KNR, O_KNROT = 0x1600, 0x1800, 0x1A00, 0x1C00
O_STAT, O_CHMAX, O_MTAB, O_MRK, O_MRV = 0x1E00, 0x1F00, 0x1F80, 0x1F90, 0x2010
O_SIM, O_POS, O_MASS, O_LOGM, O_OUT = 0x2100, 0x3100, 0x4100, 0x5100, 0x6100
DR_AGENT = 0x80000               # LPDDR5X po agentu: K na +0, V na +0x20000


class Prog:
    def __init__(self):
        self.lines, self.desc, self.dmem = [], {}, bytearray()

    def d(self, base, rows, cols, stride, dt, layout=0):
        key = (base, rows, cols, stride, dt, layout)
        if key not in self.desc:
            w = base | rows << 40 | cols << 56 | stride << 72 | dt << 96 | layout << 100
            self.desc[key] = A_DESC + len(self.dmem)
            self.dmem += w.to_bytes(16, "little")
        return self.desc[key]

    def td(self, r, *a, **k):
        self.lines += [f"li t0, {self.d(*a, **k)}", f"TD.LD td{r}, t0"]

    def __call__(self, *ls):
        self.lines += list(ls)


def gen_tile(variant, agents, nch):
    """agents: globalni indeksi agenata koje ovo polje obrađuje, redom."""
    v = variant
    P = Prog()
    n = nch * CH
    P("SEM.SIGNAL sem5", "SEM.SIGNAL sem5", "SEM.SIGNAL sem6", "SEM.SIGNAL sem6", "SEM.SIGNAL sem8",
      "SEM.SIGNAL sem12", "SEM.SIGNAL sem12", f"fli f1, {SCALE!r}", "fli f8, 1.0", "li t1, 64")
    for k, ga in enumerate(agents):
        ag = A_AG + k * AG_SZ
        dK, dV = X.DRAM_BASE + ga * DR_AGENT, X.DRAM_BASE + ga * DR_AGENT + 0x20000
        P(f"# ---- agent {ga}", "MX1.ZERO acc0", "MX1.ZERO acc1")
        P.td(7, ag + O_STAT, G, 4, 16, F32)
        # RoPE upita (i novog ključa) na poziciji upita
        P.td(0, ag + O_QCS, 1, 64, 256, F32); P("VLD v4, td0, x0")
        P.td(0, ag + O_QSN, 1, 64, 256, F32); P("VLD v5, td0, x0")
        P.td(0, ag + O_Q, G, D, 4 * D, F32); P.td(1, ag + O_QR, G, D, D, F8)
        rows = [(0, 1, g * D) for g in range(G)]
        if v == "V1":
            P.td(2, ag + O_KN, 1, D, 4 * D, F32); P.td(3, ag + O_KNR, 1, D, D, F8); P.td(4, ag + O_KNROT, 1, D, 4 * D, F32)
            rows += [(2, 3, 0), (2, 4, 0)]
        for src, dst, off in rows:
            P(f"li t2, {off}", f"li t3, {off + 64}", f"VLD v1, td{src}, t2", f"VLD v2, td{src}, t3",
              "VMUL v3, v1, v4", "VMUL v6, v2, v5", "VSUB v3, v3, v6", "VMUL v7, v2, v4", "VFMA v7, v1, v5",
              f"VST v3, td{dst}, t2", f"VST v7, td{dst}, t3")
        if v in ("V2", "V2Z"):                 # sirovi novi ključ u FP8 za sličnost na MX0
            P.td(2, ag + O_KN, 1, D, 4 * D, F32); P.td(3, ag + O_KNR, 1, D, D, F8)
            P("VLD v1, td2, x0", "VLD v2, td2, t1", "VST v1, td3, x0", "VST v2, td3, t1")
        if v == "V3":
            P.td(2, ag + O_KN, 1, D, 4 * D, F32); P("VLD v10, td2, x0", "VLD v11, td2, t1")

        def prefetch(c):
            b = c % 2
            kdst = (A_KRAW if v in ("V2", "V2Z", "V3") else A_KR) + b * 0x2000
            P.td(0, kdst, CH, D, D, F8); P.td(1, dK + c * CH * D, CH, D, D, F8)
            if v == "V2Z":
                P("DMA.2D td0, td1, w=12")
                P.td(1, A_KR + b * 0x2000, CH, D, D, F8); P("DMA.2D td1, td0, s=1, w=6")
            else:
                w = {"V0": " w=6", "V1": " w=6", "V2": " w=12", "V3": ""}[v]
                P(f"DMA.2D td0, td1, s=1,{w}" if w else "DMA.2D td0, td1, s=1")
            P.td(0, A_V + b * 0x2000, CH, D, D, F8); P.td(1, dV + c * CH * D, CH, D, D, F8)
            P("DMA.2D td0, td1, s=4, w=5")
            if v in ("V2", "V3"):
                P.td(2, ag + O_POS + c * 256, 1, 64, 256, U32)
                for base, dst in ((A_COS, A_CS), (A_SIN, A_SN)):
                    P.td(0, dst + b * 0x2000, CH, 64, 128, B16); P.td(1, base, 1, 64, 128, B16)
                    P("DMA.GATHER td0, td1, s=2")

        def core(c):
            b = c % 2
            P("SEM.WAIT sem1")
            if v not in ("V2", "V3"):
                return
            P("SEM.WAIT sem2", "SEM.WAIT sem2", "SEM.WAIT sem6")
            P.td(0, A_KRAW + b * 0x2000, CH, D, D, F8); P.td(1, A_CS + b * 0x2000, CH, 64, 128, B16)
            P.td(2, A_SN + b * 0x2000, CH, 64, 128, B16); P.td(3, A_KR + b * 0x2000, CH, D, D, F8)
            P("li s0, 0", "li s3, 0", f"li s1, {CH * D}", f"li s5, {ag + O_SIM + c * 256}", f"L{k}_{c}:",
              "add t3, s0, t1", "VLD v1, td0, s0", "VLD v2, td0, t3", "VLD v4, td1, s3", "VLD v5, td2, s3",
              "VMUL v3, v1, v4", "VMUL v6, v2, v5", "VSUB v3, v3, v6", "VMUL v7, v2, v4", "VFMA v7, v1, v5",
              "VST v3, td3, s0", "VST v7, td3, t3")
            if v == "V3":
                P("VMUL v8, v1, v10", "VFMA v8, v2, v11", "VREDSUM f6, v8", "fsw f6, 0(s5)", "addi s5, s5, 4")
            P("addi s0, s0, 128", "addi s3, s3, 64", f"blt s0, s1, L{k}_{c}")

        def arrays(c):
            b = c % 2
            kr = A_KR + b * 0x2000
            P.td(0, kr, CH, 64, D, F8, 1); P("MX0.LDW td0", "MX0.SWAP")
            P.td(1, ag + O_QR, G, 64, D, F8); P("MX0.MMZ acc0, td1")
            if v == "V1":
                P.td(2, ag + O_KNR, 1, 64, D, F8); P("MX0.MMZ acc1, td2")
            P.td(0, kr + 64, CH, 64, D, F8, 1); P("MX0.LDW td0, s=6", "MX0.SWAP")
            P.td(1, ag + O_QR + 64, G, 64, D, F8); P("MX0.MM acc0, td1")
            if v == "V1":
                P.td(2, ag + O_KNR + 64, 1, 64, D, F8); P("MX0.MM acc1, td2")
            if v in ("V2", "V2Z"):
                raw = A_KRAW + b * 0x2000
                P.td(0, raw, CH, 64, D, F8, 1); P("MX0.LDW td0", "MX0.SWAP")
                P.td(2, ag + O_KNR, 1, 64, D, F8); P("MX0.MMZ acc1, td2")
                P.td(0, raw + 64, CH, 64, D, F8, 1); P("MX0.LDW td0, s=12", "MX0.SWAP")
                P.td(2, ag + O_KNR + 64, 1, 64, D, F8); P("MX0.MM acc1, td2")
            if v in ("V1", "V2", "V2Z"):
                P("li t0, 0", "MX0.CFG t0, f0")
                P.td(2, ag + O_SIM + c * 256, 1, 64, 256, F32); P("MX0.ST td2, acc1, s=11")
            P.td(6, ag + O_LOGM + c * 256, 1, 64, 256, F32)
            P(f"li t0, {64 + 4 + (6 << 3) + 128 + (7 << 9)}", "MX0.CFG t0, f1")
            P.td(2, A_PB, G, 64, 64, F8); P("MX0.ST td2, acc0, s=7, w=8")
            P("MX1.RSCALE td7, acc0, w=7", "MX1.RSCALE td7, acc1")
            P.td(3, A_V + b * 0x2000, CH, 64, D, F8); P("MX1.LDW td3, w=4", "MX1.SWAP")
            P.td(4, A_PB, G, 64, 64, F8); P("MX1.MM acc0, td4")
            P.td(3, A_V + b * 0x2000 + 64, CH, 64, D, F8); P("MX1.LDW td3, s=5", "MX1.SWAP")
            P("MX1.MM acc1, td4, s=8")

        prefetch(0); core(0)
        for c in range(nch):
            if c + 1 < nch:
                prefetch(c + 1)
            arrays(c)
            if c + 1 < nch:
                core(c + 1)
        P(f"li t0, {256 + (7 << 9)}", "MX1.CFG t0, f0")
        P.td(5, ag + O_OUT, G, 64, 2 * D, B16); P("MX1.ST td5, acc0, s=10")
        P.td(5, ag + O_OUT + 128, G, 64, 2 * D, B16); P("MX1.ST td5, acc1, s=10")
        P("SEM.WAIT sem10", "SEM.WAIT sem10")
        if v == "V0":
            continue
        # ---- spajanje novog tokena u najsličniju stavku
        if v in ("V1", "V2", "V2Z"):
            P(*["SEM.WAIT sem11"] * nch)
        P.td(0, ag + O_SIM, nch, 64, 256, F32); P.td(1, ag + O_CHMAX, 1, nch, 4 * nch, F32)
        P(f"li s5, {ag + O_CHMAX}")
        for c in range(nch):
            P(f"li t2, {c * 64}", "VLD v1, td0, t2", "VREDMAX f6, v1", "fsw f6, 0(s5)", "addi s5, s5, 4")
        P(f"li t0, {nch}", "VSETVL x0, t0", "VLD v1, td1, x0", "VREDARGMAX a0, v1", "li t0, 64", "VSETVL x0, t0",
          "slli t2, a0, 6", "VLD v1, td0, t2", "VREDARGMAX a1, v1", "add a2, t2, a1",
          "slli a3, a2, 7", f"li t2, {ag + O_MTAB}", "sw a3, 0(t2)")
        P.td(1, dK, 1, D, D, F8); P.td(2, ag + O_MTAB, 1, 1, 4, U32); P.td(0, ag + O_MRK, 1, D, D, F8)
        P("DMA.GATHER td0, td1, s=9")
        P.td(3, dV, 1, D, D, F8); P.td(4, ag + O_MTAB, 1, 1, 4, U32); P.td(5, ag + O_MRV, 1, D, D, F8)
        P("DMA.GATHER td5, td3, s=9", "SEM.WAIT sem9", "SEM.WAIT sem9")
        P("slli t3, a2, 2", f"li t2, {ag + O_MASS}", "add t2, t2, t3", "lw t4, 0(t2)", "addi t5, t4, 1",
          "sw t5, 0(t2)", "slli t4, t4, 2", "slli t6, t5, 2",
          f"li t2, {A_MF}", "add a4, t2, t4", "flw f2, 0(a4)", "add a4, t2, t6", "flw f3, 0(a4)",
          f"li t2, {A_LT}", "add a4, t2, t6", "flw f7, 0(a4)",
          f"li t2, {ag + O_LOGM}", "add t2, t2, t3", "fsw f7, 0(t2)",
          "fdiv.s f4, f2, f3", "fdiv.s f5, f8, f3")
        kn = O_KNROT if v == "V1" else O_KN
        P.td(6, ag + kn, 1, D, 4 * D, F32); P.td(7, ag + O_VN, 1, D, 4 * D, F32)
        for row, new in ((0, 6), (5, 7)):
            for off in ("x0", "t1"):
                P(f"VLD v1, td{row}, {off}", f"VLD v2, td{new}, {off}", "VMUL.F v1, v1, f4", "VFMA.F v1, v2, f5",
                  f"VST v1, td{row}, {off}")
        P.td(1, dK, 1, D, D, F8); P.td(2, ag + O_MTAB, 1, 1, 4, U32)
        P("DMA.SCATTER td1, td0, s=9")
        P.td(3, dV, 1, D, D, F8); P.td(4, ag + O_MTAB, 1, 1, 4, U32)
        P("DMA.SCATTER td3, td5, s=9", "SEM.WAIT sem9", "SEM.WAIT sem9")
    P("wfi")
    return "\n".join(P.lines), bytes(P.dmem)


# ---------------------------------------------------------------- podaci i referenca
def _put(chip, addr, arr, dt, tile):
    chip.mem.put(addr, fp.to_bytes(np.asarray(arr, np.float32).reshape(-1), dt), tile)


def _get(chip, addr, shape, dt, tile):
    nb = int(np.prod(shape) * fp.elem_bytes(dt))
    return fp.from_bytes(chip.mem.get(addr, nb, tile), dt, int(np.prod(shape))).reshape(shape)


def _rope(x, c, s):
    h = x.shape[-1] // 2
    lo, hi = x[..., :h], x[..., h:]
    return np.concatenate([(lo * c - hi * s).astype(np.float32), (hi * c + lo * s).astype(np.float32)], -1)


def make_agent(rng, nch):
    n = nch * CH
    return dict(Q=rng.standard_normal((G, D)).astype(np.float32),
                K=fp.round_to(rng.standard_normal((n, D)), F8), V=fp.round_to(rng.standard_normal((n, D)), F8),
                kn=rng.standard_normal(D).astype(np.float32), vn=rng.standard_normal(D).astype(np.float32),
                mass=rng.integers(1, 9, n).astype(np.int32),
                pos=rng.choice(FRAME - 1, n, replace=False).astype(np.int32))


def reference(variant, a, COS, SIN, qc, qs, nch):
    n = nch * CH
    QR = fp.round_to(_rope(a["Q"], qc, qs), F8)
    Kf = a["K"]
    KR = fp.round_to(_rope(Kf, COS[a["pos"]], SIN[a["pos"]]), F8) if variant in ("V2", "V3") else Kf
    logm = np.log(a["mass"].astype(np.float32)).astype(np.float32)
    m = np.full(G, -np.inf, np.float32); l = np.zeros(G, np.float32); o = np.zeros((G, D), np.float32)
    for c in range(nch):
        sl = slice(c * CH, (c + 1) * CH)
        S = ((QR @ KR[sl].T).astype(np.float32) * np.float32(SCALE) + logm[sl]).astype(np.float32)
        mn = np.maximum(m, S.max(1)); al = np.exp(m - mn)
        p = np.exp(S - mn[:, None]).astype(np.float32)
        l = l * al + p.sum(1, dtype=np.float32); m = mn
        o = o * al[:, None] + fp.round_to(p, F8) @ a["V"][sl]
    out = fp.round_to(o / l[:, None], B16)
    merged = None
    if variant != "V0":
        if variant == "V1":
            knrot = _rope(a["kn"][None], qc, qs)[0]
            sim = KR @ fp.round_to(knrot, F8)
            knew = knrot
        elif variant in ("V2", "V2Z"):
            sim = Kf @ fp.round_to(a["kn"], F8); knew = a["kn"]
        else:
            sim = Kf @ a["kn"]; knew = a["kn"]
        j = int(np.argmax(sim))
        mj = float(a["mass"][j])
        wo, wn = np.float32(mj / (mj + 1)), np.float32(1 / (mj + 1))
        merged = (j, fp.round_to(Kf[j] * wo + knew * wn, F8), fp.round_to(a["V"][j] * wo + a["vn"] * wn, F8))
    return out, merged


def run(variant, per_tile, ntiles=1, nch=16, noc="ideal", check=True, seed=27):
    rng = np.random.default_rng(seed)
    inv = 10000.0 ** (-np.arange(64) / 64)
    ang = np.arange(FRAME)[:, None] * inv[None, :]
    COS, SIN = fp.round_to(np.cos(ang), B16), fp.round_to(np.sin(ang), B16)
    qc, qs = np.cos((FRAME - 1) * inv).astype(np.float32), np.sin((FRAME - 1) * inv).astype(np.float32)
    lists = [list(range(t * per_tile, (t + 1) * per_tile)) for t in range(ntiles)]
    progs = []
    for ags in lists:
        src, dmem = gen_tile(variant, ags, nch)
        progs.append((X.assemble(src), dmem))
    nag = ntiles * per_tile
    chip = X.Chip([p for p, _ in progs], dram_bytes=max(32 << 20, (nag + 1) * DR_AGENT),
                  timing=dict(noc_model=noc))
    agents = [make_agent(rng, nch) for _ in range(nag)]
    for t, ags in enumerate(lists):
        chip.mem.put(A_DESC, progs[t][1], t)
        _put(chip, A_COS, COS, B16, t); _put(chip, A_SIN, SIN, B16, t)
        _put(chip, A_MF, np.arange(NTAB), F32, t)
        _put(chip, A_LT, np.log(np.maximum(np.arange(NTAB), 1)), F32, t)
        for k, ga in enumerate(ags):
            a, ag = agents[ga], A_AG + k * AG_SZ
            _put(chip, ag + O_Q, a["Q"], F32, t); _put(chip, ag + O_QCS, qc, F32, t); _put(chip, ag + O_QSN, qs, F32, t)
            _put(chip, ag + O_KN, a["kn"], F32, t); _put(chip, ag + O_VN, a["vn"], F32, t)
            st = np.zeros((G, 4), np.float32); st[:, 0] = -np.inf
            _put(chip, ag + O_STAT, st, F32, t)
            _put(chip, ag + O_POS, a["pos"] * 128, U32, t)
            chip.mem.put(ag + O_MASS, a["mass"].astype("<i4").tobytes(), t)
            _put(chip, ag + O_LOGM, np.log(a["mass"]), F32, t)
            _put(chip, X.DRAM_BASE + ga * DR_AGENT, a["K"], F8, t)
            _put(chip, X.DRAM_BASE + ga * DR_AGENT + 0x20000, a["V"], F8, t)
    cyc = chip.run(max_cycles=200_000_000)
    res = dict(variant=variant, per_tile=per_tile, ntiles=ntiles, agents=nag, cycles=cyc,
               cyc_per_agent=cyc / per_tile, noc=noc)
    st = [tl.stats for tl in chip.tiles]
    res["vpu_ops"] = sum(s["vpu"] for s in st) / nag
    res["dma_busy"] = max(s["dma_busy"] for s in st) / per_tile
    res["mx_macs"] = [sum(s["mx_macs"][k] for s in st) / nag for k in range(2)]
    if check:
        err, ok = 0.0, True
        for t, ags in enumerate(lists):
            for k, ga in enumerate(ags):
                ag = A_AG + k * AG_SZ
                out, merged = reference(variant, agents[ga], COS, SIN, qc, qs, nch)
                got = _get(chip, ag + O_OUT, (G, D), B16, t)
                e = float(np.max(np.abs(got - out)) / np.max(np.abs(out)))
                err = max(err, e); ok &= e <= 1e-2
                if merged:
                    j, kr, vr = merged
                    Kg = _get(chip, X.DRAM_BASE + ga * DR_AGENT, (nch * CH, D), F8, t)
                    Vg = _get(chip, X.DRAM_BASE + ga * DR_AGENT + 0x20000, (nch * CH, D), F8, t)
                    ms = np.frombuffer(chip.mem.get(ag + O_MASS, 4 * nch * CH, t), "<i4")
                    exp_m = agents[ga]["mass"].copy(); exp_m[j] += 1
                    ok &= bool(np.array_equal(Kg[j], kr) and np.array_equal(Vg[j], vr) and np.array_equal(ms, exp_m))
        res.update(err=err, ok=ok)
    return res


def table(rows):
    ghz = X.machine.T["clock_ghz"]
    out = ["| var. | agenata (polja x po polju) | taktova po agentu | µs po agentu | VPU op. po agentu | DMA zauzet po agentu | greška | ok |",
           "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        out.append(f"| {r['variant']} | {r['agents']} ({r['ntiles']} x {r['per_tile']}) | {r['cyc_per_agent']:,.0f} | "
                   f"{r['cyc_per_agent'] / (ghz * 1e3):.1f} | {r['vpu_ops']:,.0f} | {r['dma_busy']:,.0f} | "
                   f"{r.get('err', float('nan')):.2e} | {r.get('ok', '-')} |")
    return "\n".join(out)


if __name__ == "__main__":
    rows = []
    for v in VARIANTS:
        for pt in (1, 2, 11):
            rows.append(run(v, pt)); print(rows[-1], flush=True)
    print(table(rows))
