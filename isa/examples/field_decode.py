"""Q-027: korak dekodiranja jednog globalnog sloja atencije nad poljem fiksne veličine (P-012).

Jedan agent, jedan sloj, jedna KV glava sa G upitnih glava (GQA). Polje ima N stavki (komadi po 64), dimenzija glave D,
od koje se prvih ROT = 128 dimenzija rotira (D = 128: običan RoPE; Gemma 4 E2B globalni slojevi: D = 512, p-RoPE 0,25).
Ključevi i vrednosti u FP8 ili BF16 u LPDDR5X. Svaka stavka ima masu (broj spojenih tokena) i poziciju u okviru.

Korak, po komadu od 64 stavke:
  DMA K i V iz LPDDR5X (NBUF bafera, DMA ide NBUF - 1 komada unapred)  ->  [RoPE prvih ROT dimenzija ključeva]
  ->  MX0: S = Q K^T (D / 64 blokova), epilog: skala, bias = log(masa), online softmax -> P (FP8)
  ->  MX1: O = O * alfa + P V (D / 64 blokova u acc0..acc7)
posle poslednjeg komada: O / l (BF16), pa spajanje novog tokena u najsličniju stavku (argmax sličnosti,
DMA.GATHER reda, težinska sredina na VPU-u, DMA.SCATTER nazad, masa + 1).

Varijante:
  V0  samo atencija nad poljem sa bias = log(masa); bez spajanja i bez RoPE-a ključeva (donja granica)
  V1  + spajanje; ključevi u polju već rotirani (pozicije se ne menjaju pojedinačno), sličnost novog ključa računa
      MX0 nad istim težinama (dodatni red, bez LDW)
  V2  + RoPE ključeva na VPU-u (pozicija po ključu, cos/sin kroz DMA.GATHER iz SRAM tabele) + sličnost na MX0 nad
      sirovim ključevima (dodatni LDW za rotirane blokove)
  V2Z kao V2, ali RoPE radi DMA (Xcry_Zkvrot): sirovi ključ stiže jednom, DMA upisuje i rotirani deo (ovde kopija
      SRAM -> SRAM; sama rotacija se ne računa, pa je ovo gornja granica cene, a niz vidi nerotirane ključeve)
  V2R kao V2Z, ali sa pravom instrukcijom DMA.ROPE (0.4.4, Xcry_Zkvrot, revizija E): ključevi su zaista rotirani i
      proveravaju se prema referenci iz V2; trake za rotaciju po kvrot_pairs_per_cycle (procena)
  V2D kao V2R, ali sa DMA.ROPE2 (0.4.5): ključ se čita iz LPDDR5X jednom, a DMA upisuje i sirovi (KRAW) i rotirani
      deo (KR) u istom prolazu, bez drugog prolaza kroz SRAM; oba upisa dele DMA port za upis (kvrot_write_bytes_per_cycle)
  V3  + RoPE i sličnost, oboje na VPU-u (naivno)

    python3 examples/field_decode.py            # tabela za D = 128 i za Gemma 4 E2B (D = 512)
"""
import os
import sys
import math
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import xcrysim as X                                   # noqa: E402
from xcrysim import fp                                # noqa: E402

G, CH, ROT_FIX = 8, 64, 128
FRAME = 1072                     # pozicije 0 .. 1071 (okvir iz rada za Gemma 4 E2B)
F8, B16, F32, U32 = fp.FP8E4M3, fp.BF16, fp.FP32, fp.U32
VARIANTS = ("V0", "V1", "V2", "V2Z", "V2R", "V2D", "V3")
SRAM_TOP = 0x280000
NTAB = 2048
NSEG = 8                         # RoPE petlja u delovima, između njih nalozi nizova
NBUF = 3                         # baferi po komadu (K, rotirani K, V, cos, sin): DMA ide NBUF - 1 komada unapred


class Layout:
    """Raspored SRAM-a polja i LPDDR5X-a za dati D, dt polja i broj komada."""
    def __init__(self, D, dt, nch, per_tile, cst=False):
        self.D, self.dt, self.eb, self.n = D, dt, int(fp.elem_bytes(dt)), nch * CH
        self.top = 0
        a = self.alloc
        self.COS, self.SIN = a(FRAME * 128), a(FRAME * 128)
        self.CST = a(FRAME * 256) if cst else None      # V2R: red p = [cos (64) | sin (64)] u BF16, za DMA.ROPE
        self.KRAW = [a(CH * D * self.eb) for _ in range(NBUF)]
        self.KR = [a(CH * ROT_FIX * self.eb) for _ in range(NBUF)]
        self.V = [a(CH * D * self.eb) for _ in range(NBUF)]
        self.CS = [a(CH * 128) for _ in range(NBUF)]
        self.SN = [a(CH * 128) for _ in range(NBUF)]
        self.PB, self.MF, self.LT = a(G * 64), a(NTAB * 4), a(NTAB * 4)
        n, eb = self.n, self.eb
        self.ag = []
        for _ in range(per_tile):
            self.ag.append(dict(Q=a(G * D * 4), QR=a(G * D * eb), QCS=a(256), QSN=a(256), KN=a(D * 4), VN=a(D * 4),
                                KNR=a(D * eb), KNROT=a(D * 4), STAT=a(G * 16), CHMAX=a(256), MTAB=a(16),
                                MRK=a(D * eb), MRV=a(D * eb), SIM=a(n * 4), POS=a(n * 4), MASS=a(n * 4),
                                LOGM=a(n * 4), OUT=a(G * D * 2), POSI=a(n * 4) if cst else None))
        self.DESC = a(0)
        self.dram_agent = 1 << max(20, (2 * n * D * eb - 1).bit_length())
        self.vofs = self.dram_agent // 2

    def alloc(self, size):
        base = self.top
        self.top = (self.top + size + 255) // 256 * 256
        return base


class Prog:
    def __init__(self, desc_base):
        self.lines, self.desc, self.dmem, self.base = [], {}, bytearray(), desc_base

    def d(self, base, rows, cols, stride, dt, layout=0):
        key = (base, rows, cols, stride, dt, layout)
        if key not in self.desc:
            w = base | rows << 40 | cols << 56 | stride << 72 | dt << 96 | layout << 100
            self.desc[key] = self.base + len(self.dmem)
            self.dmem += w.to_bytes(16, "little")
        return self.desc[key]

    def td(self, r, *a, **k):
        self.lines += [f"li t0, {self.d(*a, **k)}", f"TD.LD td{r}, t0"]

    def __call__(self, *ls):
        self.lines += list(ls)


def gen_tile(variant, agents, nch, L):
    """agents: globalni indeksi agenata koje ovo polje obrađuje, redom."""
    v, D, dt, eb = variant, L.D, L.dt, L.eb
    nb, rb = D // 64, ROT_FIX // 64
    rotbuf = v in ("V2", "V2Z", "V2R", "V2D", "V3")
    sim_mx = v in ("V1", "V2", "V2Z", "V2R", "V2D")
    P = Prog(L.DESC)
    P(*[f"SEM.SIGNAL sem{s}" for s in (5, 6, 12) for _ in range(NBUF)], "SEM.SIGNAL sem8", f"fli f1, {1.0 / math.sqrt(D)!r}", "fli f8, 1.0", "li t1, 64")
    for k, ga in enumerate(agents):
        A = L.ag[k]
        dK = X.DRAM_BASE + ga * L.dram_agent
        dV = dK + L.vofs
        P(f"# ---- agent {ga}", "MX1.ZERO acc0", "MX1.ZERO acc1")
        P.td(7, A["STAT"], G, 4, 16, F32)
        # RoPE upita (i novog ključa) na poziciji upita; ostatak dimenzija se samo prepisuje
        P.td(0, A["QCS"], 1, 64, 256, F32); P("VLD v4, td0, x0")
        P.td(0, A["QSN"], 1, 64, 256, F32); P("VLD v5, td0, x0")
        P.td(0, A["Q"], G, D, 4 * D, F32); P.td(1, A["QR"], G, D, D * eb, dt)
        rows = [(0, (1,), g * D) for g in range(G)]
        if v == "V1":
            P.td(2, A["KN"], 1, D, 4 * D, F32); P.td(3, A["KNR"], 1, D, D * eb, dt); P.td(4, A["KNROT"], 1, D, 4 * D, F32)
            rows.append((2, (3, 4), 0))
        for src, dsts, off in rows:
            P(f"li t2, {off}", f"li t3, {off + 64}", f"VLD v1, td{src}, t2", f"VLD v2, td{src}, t3",
              "VMUL v3, v1, v4", "VMUL v6, v2, v5", "VSUB v3, v3, v6", "VMUL v7, v2, v4", "VFMA v7, v1, v5")
            for dd in dsts:
                P(f"VST v3, td{dd}, t2", f"VST v7, td{dd}, t3")
            for j in range(rb, nb):
                P(f"li t2, {off + 64 * j}", f"VLD v1, td{src}, t2", *[f"VST v1, td{dd}, t2" for dd in dsts])
        if v in ("V2", "V2Z", "V2R", "V2D"):          # sirovi novi ključ u dt polja za sličnost na MX0
            P.td(2, A["KN"], 1, D, 4 * D, F32); P.td(3, A["KNR"], 1, D, D * eb, dt)
            for j in range(nb):
                P(f"li t2, {64 * j}", "VLD v1, td2, t2", "VST v1, td3, t2")
        if v == "V3":
            P.td(2, A["KN"], 1, D, 4 * D, F32)
            for j in range(nb):
                P(f"li t2, {64 * j}", f"VLD v{10 + j}, td2, t2")

        def prefetch(c):
            b = c % NBUF
            P.td(0, L.KRAW[b], CH, D, D * eb, dt); P.td(1, dK + c * CH * D * eb, CH, D, D * eb, dt)
            if v == "V2Z":
                P("DMA.2D td0, td1, w=12")
                P.td(0, L.KRAW[b], CH, ROT_FIX, D * eb, dt); P.td(1, L.KR[b], CH, ROT_FIX, ROT_FIX * eb, dt)
                P("DMA.2D td1, td0, s=1, w=6")
            elif v == "V2R":                   # 0.4.4: sirovi ključ, pa DMA.ROPE prvih ROT_FIX kolona u KR
                P("DMA.2D td0, td1, w=12")
                P.td(0, L.KRAW[b], CH, ROT_FIX, D * eb, dt); P.td(1, A["POSI"] + c * 256, 1, 64, 256, U32)
                P.td(2, L.CST, FRAME, 128, 256, B16); P.td(3, L.KR[b], CH, ROT_FIX, ROT_FIX * eb, dt)
                P("DMA.ROPE td3, td0, s=1, w=6")
            elif v == "V2D":                   # 0.4.5: jedno čitanje iz LPDDR5X, rotirani deo u KR i sirovi ključ u KRAW
                P.td(3, dK + c * CH * D * eb, CH, D, D * eb, dt); P.td(4, A["POSI"] + c * 256, 1, 64, 256, U32)
                P.td(5, L.CST, FRAME, 128, 256, B16); P.td(0, L.KR[b], CH, ROT_FIX, ROT_FIX * eb, dt)
                P.td(1, L.KRAW[b], CH, D, D * eb, dt)
                P("DMA.ROPE2 td0, td3, s=1, w=12")   # sem12 (poslednji LDW sirovih) dolazi posle LDW rotiranih: oba bafera slobodna
            else:
                P("DMA.2D td0, td1, s=1, w=12")
            if v in ("V2", "V3"):              # cos / sin pre V: jezgro ih čeka, V čeka tek niz
                P.td(2, A["POS"] + c * 256, 1, 64, 256, U32)
                for base, dst in ((L.COS, L.CS), (L.SIN, L.SN)):
                    P.td(0, dst[b], CH, 64, 128, B16); P.td(1, base, 1, 64, 128, B16)
                    P("DMA.GATHER td0, td1, s=2")
            P.td(0, L.V[b], CH, D, D * eb, dt); P.td(1, dV + c * CH * D * eb, CH, D, D * eb, dt)
            P("DMA.2D td0, td1, s=4, w=5")

        def vpu_tds(b):
            P.td(0, L.KRAW[b], CH, D, D * eb, dt); P.td(1, L.CS[b], CH, 64, 128, B16)
            P.td(2, L.SN[b], CH, 64, 128, B16); P.td(3, L.KR[b], CH, ROT_FIX, ROT_FIX * eb, dt)

        def core(c, groups=()):
            """Čekanje na podatke komada c i RoPE na VPU-u, sa nalozima nizova za prethodni komad (groups)
            umetnutim između delova petlje: red naloga ima 8 mesta, pa bi jezgro inače stajalo dok se ne isprazni."""
            groups = list(groups)
            b = c % NBUF
            if v not in ("V2", "V3"):
                for g in groups:
                    P(*g)
                P("SEM.WAIT sem1")
                return
            head, groups = groups[:2], groups[2:]
            for g in head:
                P(*g)
            P("SEM.WAIT sem1", "SEM.WAIT sem2", "SEM.WAIT sem2", "SEM.WAIT sem6")
            same = D == ROT_FIX                 # isti korak kroz sirove i rotirane ključeve: jedan registar
            ko, kh = ("s0", "t3") if same else ("s6", "t4")
            P("li s0, 0", "li s3, 0", *([] if same else ["li s6, 0"]), f"li s5, {A['SIM'] + c * 256}")
            nseg = NSEG
            per = -(-len(groups) // nseg) if groups else 0
            for seg in range(nseg):
                vpu_tds(b)
                P(f"li s1, {(seg + 1) * (CH // nseg) * D}", f"L{k}_{c}_{seg}:",
                  "add t3, s0, t1", *([] if same else ["add t4, s6, t1"]), "VLD v1, td0, s0", "VLD v2, td0, t3",
                  "VLD v4, td1, s3", "VLD v5, td2, s3", "VMUL v3, v1, v4", "VMUL v6, v2, v5", "VSUB v3, v3, v6",
                  "VMUL v7, v2, v4", "VFMA v7, v1, v5", f"VST v3, td3, {ko}", f"VST v7, td3, {kh}")
                if v == "V3":
                    P("VMUL v8, v1, v10", "VFMA v8, v2, v11")
                    for j in range(rb, nb):
                        P(f"addi t5, s0, {64 * j}", "VLD v9, td0, t5", f"VFMA v8, v9, v{10 + j}")
                    P("VREDSUM f6, v8", "fsw f6, 0(s5)", "addi s5, s5, 4")
                P(f"addi s0, s0, {D}", "addi s3, s3, 64", *([] if same else [f"addi s6, s6, {ROT_FIX}"]),
                  f"blt s0, s1, L{k}_{c}_{seg}")
                for g in groups[seg * per:(seg + 1) * per]:
                    P(*g)
            if v == "V3" and nb == rb:          # niz ne čita sirove ključeve: jezgro oslobađa bafer
                P("SEM.SIGNAL sem12")

        def arrays(c):
            """Nalozi nizova za komad c, u grupama (svaka grupa ide u red naloga zajedno)."""
            saved, P.lines = P.lines, []
            groups = []

            def cut():
                if P.lines:
                    groups.append(P.lines)
                P.lines = []
            b = c % NBUF
            first_sim = [True]

            def sim_mm(j):
                P.td(2, A["KNR"] + 64 * j * eb, 1, 64, D * eb, dt)
                P(f"MX0.{'MMZ' if first_sim[0] else 'MM'} acc1, td2"); first_sim[0] = False

            raw_lds = [j for j in range(nb) if not (rotbuf and j < rb)]
            if v in ("V2", "V2Z", "V2R", "V2D"):
                raw_lds += list(range(rb))
            last_raw = len(raw_lds)
            nraw = 0
            for j in range(nb):
                if rotbuf and j < rb:
                    P.td(0, L.KR[b] + 64 * j * eb, CH, 64, ROT_FIX * eb, dt, 1)
                    s = " s=6" if j == rb - 1 and v != "V2D" else ""
                else:
                    P.td(0, L.KRAW[b] + 64 * j * eb, CH, 64, D * eb, dt, 1)
                    nraw += 1
                    s = " s=12" if nraw == last_raw else ""
                P(f"MX0.LDW td0,{s}" if s else "MX0.LDW td0", "MX0.SWAP")
                P.td(1, A["QR"] + 64 * j * eb, G, 64, D * eb, dt); P(f"MX0.{'MMZ' if j == 0 else 'MM'} acc0, td1")
                if v == "V1" or (v in ("V2", "V2Z", "V2R", "V2D") and j >= rb):
                    sim_mm(j)
                cut()
            if v in ("V2", "V2Z", "V2R", "V2D"):
                for j in range(rb):
                    P.td(0, L.KRAW[b] + 64 * j * eb, CH, 64, D * eb, dt, 1)
                    nraw += 1
                    P("MX0.LDW td0, s=12" if nraw == last_raw else "MX0.LDW td0", "MX0.SWAP")
                    sim_mm(j)
                    cut()
            if sim_mx:
                P("li t0, 0", "MX0.CFG t0, f0")
                P.td(2, A["SIM"] + c * 256, 1, 64, 256, F32); P("MX0.ST td2, acc1, s=11")
            P.td(6, A["LOGM"] + c * 256, 1, 64, 256, F32)
            P(f"li t0, {64 + 4 + (6 << 3) + 128 + (7 << 9)}", "MX0.CFG t0, f1")
            P.td(2, L.PB, G, 64, 64, F8); P("MX0.ST td2, acc0, s=7, w=8")
            cut()
            for j in range(nb):
                P(f"MX1.RSCALE td7, acc{j}, w=7" if j == 0 else f"MX1.RSCALE td7, acc{j}")
            cut()
            for j in range(nb):
                P.td(4, L.PB, G, 64, 64, F8); P.td(3, L.V[b] + 64 * j * eb, CH, 64, D * eb, dt)
                opts = [o for o in ((" w=4" if j == 0 else ""), (" s=5" if j == nb - 1 else "")) if o]
                P("MX1.LDW td3," + ",".join(opts) if opts else "MX1.LDW td3", "MX1.SWAP")
                P(f"MX1.MM acc{j}, td4, s=8" if j == nb - 1 else f"MX1.MM acc{j}, td4")
                cut()
            cut()
            P.lines = saved
            return groups

        for c in range(min(NBUF - 1, nch)):
            prefetch(c)
        core(0)
        for c in range(nch):
            if c + NBUF - 1 < nch:
                prefetch(c + NBUF - 1)
            groups = arrays(c)
            if c + 1 < nch:
                core(c + 1, groups)
            else:
                for g in groups:
                    P(*g)

        P(f"li t0, {256 + (7 << 9)}", "MX1.CFG t0, f0")
        for j in range(nb):
            P.td(5, A["OUT"] + 128 * j, G, 64, 2 * D, B16); P(f"MX1.ST td5, acc{j}, s=10")
        P(*["SEM.WAIT sem10"] * nb)
        if v == "V0":
            continue
        # ---- spajanje novog tokena u najsličniju stavku
        if sim_mx:
            P(*["SEM.WAIT sem11"] * nch)
        P.td(0, A["SIM"], nch, 64, 256, F32); P.td(1, A["CHMAX"], 1, nch, 4 * nch, F32)
        P(f"li s5, {A['CHMAX']}")
        for c in range(nch):
            P(f"li t2, {c * 64}", "VLD v1, td0, t2", "VREDMAX f6, v1", "fsw f6, 0(s5)", "addi s5, s5, 4")
        sh = (D * eb).bit_length() - 1
        P(f"li t0, {nch}", "VSETVL x0, t0", "VLD v1, td1, x0", "VREDARGMAX a0, v1", "li t0, 64", "VSETVL x0, t0",
          "slli t2, a0, 6", "VLD v1, td0, t2", "VREDARGMAX a1, v1", "add a2, t2, a1",
          f"slli a3, a2, {sh}", f"li t2, {A['MTAB']}", "sw a3, 0(t2)")
        P.td(1, dK, 1, D, D * eb, dt); P.td(2, A["MTAB"], 1, 1, 4, U32); P.td(0, A["MRK"], 1, D, D * eb, dt)
        P("DMA.GATHER td0, td1, s=9")
        P.td(3, dV, 1, D, D * eb, dt); P.td(4, A["MTAB"], 1, 1, 4, U32); P.td(5, A["MRV"], 1, D, D * eb, dt)
        P("DMA.GATHER td5, td3, s=9", "SEM.WAIT sem9", "SEM.WAIT sem9")
        P("slli t3, a2, 2", f"li t2, {A['MASS']}", "add t2, t2, t3", "lw t4, 0(t2)", "addi t5, t4, 1",
          "sw t5, 0(t2)", "slli t4, t4, 2", "slli t6, t5, 2",
          f"li t2, {L.MF}", "add a4, t2, t4", "flw f2, 0(a4)", "add a4, t2, t6", "flw f3, 0(a4)",
          f"li t2, {L.LT}", "add a4, t2, t6", "flw f7, 0(a4)",
          f"li t2, {A['LOGM']}", "add t2, t2, t3", "fsw f7, 0(t2)",
          "fdiv.s f4, f2, f3", "fdiv.s f5, f8, f3")
        kn = A["KNROT"] if v == "V1" else A["KN"]
        P.td(6, kn, 1, D, 4 * D, F32); P.td(7, A["VN"], 1, D, 4 * D, F32)
        for row, new in ((0, 6), (5, 7)):
            for j in range(nb):
                P(f"li t2, {64 * j}", f"VLD v1, td{row}, t2", f"VLD v2, td{new}, t2", "VMUL.F v1, v1, f4",
                  "VFMA.F v1, v2, f5", f"VST v1, td{row}, t2")
        P.td(1, dK, 1, D, D * eb, dt); P.td(2, A["MTAB"], 1, 1, 4, U32)
        P("DMA.SCATTER td1, td0, s=9")
        P.td(3, dV, 1, D, D * eb, dt); P.td(4, A["MTAB"], 1, 1, 4, U32)
        P("DMA.SCATTER td3, td5, s=9", "SEM.WAIT sem9", "SEM.WAIT sem9")
    P("wfi")
    if L.DESC + len(P.dmem) > SRAM_TOP:
        raise ValueError("deskriptori ne staju u SRAM polja")
    return "\n".join(P.lines), bytes(P.dmem)


# ---------------------------------------------------------------- podaci i referenca
def _put(chip, addr, arr, dt, tile):
    chip.mem.put(addr, fp.to_bytes(np.asarray(arr, np.float32).reshape(-1), dt), tile)


def _get(chip, addr, shape, dt, tile):
    nb = int(np.prod(shape) * fp.elem_bytes(dt))
    return fp.from_bytes(chip.mem.get(addr, nb, tile), dt, int(np.prod(shape))).reshape(shape)


def _rope(x, c, s):
    """RoPE prvih ROT_FIX dimenzija (raspored rotate-half unutar rotiranog dela); ostatak se ne menja."""
    h = ROT_FIX // 2
    lo, hi = x[..., :h], x[..., h:ROT_FIX]
    return np.concatenate([(lo * c - hi * s).astype(np.float32), (hi * c + lo * s).astype(np.float32),
                           x[..., ROT_FIX:].astype(np.float32)], -1)


def make_agent(rng, nch, D=128, dt=F8):
    n = nch * CH
    return dict(Q=rng.standard_normal((G, D)).astype(np.float32),
                K=fp.round_to(rng.standard_normal((n, D)), dt), V=fp.round_to(rng.standard_normal((n, D)), dt),
                kn=rng.standard_normal(D).astype(np.float32), vn=rng.standard_normal(D).astype(np.float32),
                mass=rng.integers(1, 9, n).astype(np.int32),
                pos=rng.choice(FRAME - 1, n, replace=False).astype(np.int32))


def reference(variant, a, COS, SIN, qc, qs, nch, dt=F8):
    D = a["Q"].shape[1]
    QR = fp.round_to(_rope(a["Q"], qc, qs), dt)
    Kf = a["K"]
    if variant in ("V2", "V2R", "V2D", "V3"):
        KR = np.concatenate([fp.round_to(_rope(Kf, COS[a["pos"]], SIN[a["pos"]])[:, :ROT_FIX], dt), Kf[:, ROT_FIX:]], 1)
    else:
        KR = Kf
    logm = np.log(a["mass"].astype(np.float32)).astype(np.float32)
    m = np.full(G, -np.inf, np.float32); l = np.zeros(G, np.float32); o = np.zeros((G, D), np.float32)
    for c in range(nch):
        sl = slice(c * CH, (c + 1) * CH)
        S = ((QR @ KR[sl].T).astype(np.float32) * np.float32(1.0 / math.sqrt(D)) + logm[sl]).astype(np.float32)
        mn = np.maximum(m, S.max(1)); al = np.exp(m - mn)
        p = np.exp(S - mn[:, None]).astype(np.float32)
        l = l * al + p.sum(1, dtype=np.float32); m = mn
        o = o * al[:, None] + fp.round_to(p, F8) @ a["V"][sl]
    out = fp.round_to(o / l[:, None], B16)
    merged = None
    if variant != "V0":
        if variant == "V1":
            knew = _rope(a["kn"][None], qc, qs)[0]
            sim = KR @ fp.round_to(knew, dt)
        elif variant in ("V2", "V2Z", "V2R", "V2D"):
            sim = Kf @ fp.round_to(a["kn"], dt); knew = a["kn"]
        else:
            sim = Kf @ a["kn"]; knew = a["kn"]
        j = int(np.argmax(sim))
        mj = float(a["mass"][j])
        wo, wn = np.float32(mj / (mj + 1)), np.float32(1 / (mj + 1))
        merged = (j, fp.round_to(Kf[j] * wo + knew * wn, dt), fp.round_to(a["V"][j] * wo + a["vn"] * wn, dt))
    return out, merged


def run(variant, per_tile, ntiles=1, nch=16, noc="ideal", check=True, seed=27, D=128, dt=F8, timing=None):
    rng = np.random.default_rng(seed)
    L = Layout(D, dt, nch, per_tile, cst=variant in ("V2R", "V2D"))
    inv = 10000.0 ** (-np.arange(64) / 64)
    ang = np.arange(FRAME)[:, None] * inv[None, :]
    COS, SIN = fp.round_to(np.cos(ang), B16), fp.round_to(np.sin(ang), B16)
    qc, qs = np.cos((FRAME - 1) * inv).astype(np.float32), np.sin((FRAME - 1) * inv).astype(np.float32)
    lists = [list(range(t * per_tile, (t + 1) * per_tile)) for t in range(ntiles)]
    progs = []
    for ags in lists:
        src, dmem = gen_tile(variant, ags, nch, L)
        progs.append((X.assemble(src), dmem))
    nag = ntiles * per_tile
    chip = X.Chip([p for p, _ in progs], dram_bytes=max(32 << 20, (nag + 1) * L.dram_agent),
                  timing=dict(noc_model=noc, **(timing or {})), rev="E" if variant in ("V2R", "V2D") else "D")
    agents = [make_agent(rng, nch, D, dt) for _ in range(nag)]
    for t, ags in enumerate(lists):
        chip.mem.put(L.DESC, progs[t][1], t)
        _put(chip, L.COS, COS, B16, t); _put(chip, L.SIN, SIN, B16, t)
        if L.CST is not None:
            _put(chip, L.CST, np.concatenate([COS, SIN], 1), B16, t)
        _put(chip, L.MF, np.arange(NTAB), F32, t)
        _put(chip, L.LT, np.log(np.maximum(np.arange(NTAB), 1)), F32, t)
        for k, ga in enumerate(ags):
            a, A = agents[ga], L.ag[k]
            _put(chip, A["Q"], a["Q"], F32, t); _put(chip, A["QCS"], qc, F32, t); _put(chip, A["QSN"], qs, F32, t)
            _put(chip, A["KN"], a["kn"], F32, t); _put(chip, A["VN"], a["vn"], F32, t)
            st = np.zeros((G, 4), np.float32); st[:, 0] = -np.inf
            _put(chip, A["STAT"], st, F32, t)
            _put(chip, A["POS"], a["pos"] * 128, U32, t)
            if A["POSI"] is not None:
                _put(chip, A["POSI"], a["pos"], U32, t)
            chip.mem.put(A["MASS"], a["mass"].astype("<i4").tobytes(), t)
            _put(chip, A["LOGM"], np.log(a["mass"]), F32, t)
            _put(chip, X.DRAM_BASE + ga * L.dram_agent, a["K"], dt, t)
            _put(chip, X.DRAM_BASE + ga * L.dram_agent + L.vofs, a["V"], dt, t)
    cyc = chip.run(max_cycles=500_000_000)
    res = dict(variant=variant, per_tile=per_tile, ntiles=ntiles, agents=nag, cycles=cyc, D=D, rot=ROT_FIX,
               dt=fp.NAMES.get(dt, dt), keys=nch * CH, cyc_per_agent=cyc / per_tile, noc=noc)
    st = [tl.stats for tl in chip.tiles]
    res["vpu_ops"] = sum(s["vpu"] for s in st) / nag
    res["dma_busy"] = max(s["dma_busy"] for s in st) / per_tile
    if check:
        err, ok = 0.0, True
        for t, ags in enumerate(lists):
            for k, ga in enumerate(ags):
                A = L.ag[k]
                out, merged = reference(variant, agents[ga], COS, SIN, qc, qs, nch, dt)
                got = _get(chip, A["OUT"], (G, D), B16, t)
                e = float(np.max(np.abs(got - out)) / np.max(np.abs(out)))
                err = max(err, e); ok &= e <= 1e-2
                if merged:
                    j, kr, vr = merged
                    base = X.DRAM_BASE + ga * L.dram_agent
                    Kg = _get(chip, base, (nch * CH, D), dt, t)
                    Vg = _get(chip, base + L.vofs, (nch * CH, D), dt, t)
                    ms = np.frombuffer(chip.mem.get(A["MASS"], 4 * nch * CH, t), "<i4")
                    exp_m = agents[ga]["mass"].copy(); exp_m[j] += 1
                    ok &= bool(np.array_equal(Kg[j], kr) and np.array_equal(Vg[j], vr) and np.array_equal(ms, exp_m))
        res.update(err=err, ok=ok)
    return res


def table(rows):
    ghz = X.machine.T["clock_ghz"]
    out = ["| var. | D / dt | agenata (polja x po polju) | taktova po agentu | µs po agentu | DMA zauzet po agentu | greška | ok |",
           "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        out.append(f"| {r['variant']} | {r['D']} / {r['dt']} | {r['agents']} ({r['ntiles']} x {r['per_tile']}) | "
                   f"{r['cyc_per_agent']:,.0f} | {r['cyc_per_agent'] / (ghz * 1e3):.1f} | {r['dma_busy']:,.0f} | "
                   f"{r.get('err', float('nan')):.2e} | {r.get('ok', '-')} |")
    return "\n".join(out)


if __name__ == "__main__":
    rows = []
    for D in (128, 512):
        for v in VARIANTS:
            rows.append(run(v, 1, D=D)); print(rows[-1], flush=True)
    print(table(rows))
