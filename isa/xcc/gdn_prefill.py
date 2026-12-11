"""Chunked prefill of one Gated DeltaNet head on one tile (Xcry 0.3.1), WY form, chunk C = 64.

Recurrence (state S is dv x dk, as in examples/gdn.s):
    S_t = a_t S_{t-1} (I - b_t k_t k_t^T) + b_t v_t k_t^T,   o_t = S_t q_t,   a_t = exp(g_t)

Per chunk, with G = cumsum(g), gam = exp(G), and S0 the state entering the chunk:
    A   = strict_lower( (gam*K) (K/gam)^T ),   L = diag(b) A
    E   = (I + L)^-1  diag(b) (V - (gam*K) S0^T)                  # the WY "pseudo values"
    O   = (gam*Q) S0^T + lower( (gam*Q) (K/gam)^T ) E
    S1  = gam_C S0 + E^T ((gam_C/gam)*K)
(I + L)^-1 = (I - L)(I + L^2)(I + L^4)(I + L^8)(I + L^16)(I + L^32), exact because L^64 = 0.

Mapping:
    core      cumulative sum of the log-gates (64 fadd)
    VPU       exp of the cumulative gates into four row-statistics tables (col 2 = row scale)
    MX0       row scaling (identity weights + ROWSCALE epilogue), the two C x C products with the
              triangular mask in the epilogue, the inverse by repeated squaring, E and O
    MX1       holds the state S in FP32 in acc0 / acc1 (dk blocks) for the whole sequence
All matrices that enter an array are BF16 (two passes, half the FP8 rate); accumulation is FP32.
Synchronisation: every MX0.ST signals sem1, every MX1.ST sem2; the generator waits for the n-th
store before the first instruction that reads its buffer. Chunks are separated by FENCE.ACC.
"""
import numpy as np

BF16, FP32 = 1, 0
C, D = 64, 128
FIELDS = ("base", "basehi", "rows", "cols", "stride", "dt", "layout")


class Gen:
    def __init__(self):
        self.L = []
        self.td = [dict() for _ in range(8)]
        self.n = {0: 0, 1: 0}       # stores issued per array
        self.w = {0: 0, 1: 0}       # stores already waited for
        self.ready = {}             # buffer name -> (array, store index)

    def e(self, s):
        self.L.append("    " + s)

    def desc(self, td, base, rows, cols, stride, dt, layout=0):
        want = dict(base=base & 0xFFFFFFFF, basehi=base >> 32, rows=rows, cols=cols, stride=stride, dt=dt, layout=layout)
        for k in FIELDS:
            if self.td[td].get(k) != want[k]:
                self.e(f"li t0, {want[k]}")
                self.e(f"TD.SET td{td}, t0, {k}")
                self.td[td][k] = want[k]
        return f"td{td}"

    def need(self, *bufs):
        for b in bufs:
            if b in self.ready:
                a, idx = self.ready[b]
                while self.w[a] < idx:
                    self.e(f"SEM.WAIT sem{a + 1}")
                    self.w[a] += 1

    def st(self, arr, td, acc, buf):
        self.n[arr] += 1
        self.e(f"MX{arr}.ST {td}, {acc}, s={arr + 1}")
        self.ready[buf] = (arr, self.n[arr])

    def fence(self):
        self.e("FENCE.ACC")
        for a in (0, 1):
            while self.w[a] < self.n[a]:
                self.e(f"SEM.WAIT sem{a + 1}")
                self.w[a] += 1


def layout_basic(T):
    """SRAM addresses (bytes)."""
    A, off = {}, 0

    def take(name, nbytes, align=256):
        nonlocal off
        off = (off + align - 1) // align * align
        A[name] = off
        off += nbytes
    for nm in ("K", "V", "Q"):
        take(nm, T * D * 2)
    take("g", T * 4); take("beta", T * 4)
    take("S0", D * D * 2); take("O", T * D * 4); take("Sout", D * D * 4)
    take("I", C * C * 2); take("NI", C * C * 2)
    for nm in ("RHS", "E", "Ed0", "Ed1"):
        take(nm, C * D * 2)
    for nm in ("L", "Ln", "Aqk", "P2", "P4", "P8", "P16", "P32", "X", "Tinv"):
        take(nm, C * C * 2)
    take("Sbuf", D * D * 2)
    take("G", C * 4)
    for p in (0, 1):
        for nm in ("STg", "STgb", "STb", "STd"):
            take(f"{nm}{p}", C * 16)
        take(f"STs{p}", D * 16)
        take(f"CSi{p}", C * 4)
    take("cst", 64)
    A["_end"] = off
    return A


def gen_prefill_basic(T):
    """First schedule: ISA 0.3 only (two accumulators per array), chunks separated by waits."""
    assert T % C == 0
    A = layout_basic(T)
    g = Gen()
    e = g.e
    L = g.L
    L.append(f"# xcc gdn_prefill: one Gated DeltaNet head, {T} tokens, chunks of {C}, d = {D}")
    e(f"li a6, {A['cst']}")
    e("flw f10, 0(a6)            # -1.0")
    e("flw f11, 4(a6)            # 0.0")

    def cfg(arr, rowscale=None, colscale=None, neg=False, mask=0):
        c = 64 if neg else 0
        if rowscale is not None:
            g.desc(6, A[rowscale], D if rowscale.startswith("STs") else C, 4, 16, FP32)
            c |= (3 << 7) | (6 << 9)
        if colscale is not None:
            g.desc(5, A[colscale], 1, C, C * 4, FP32)
            c |= (1 << 12) | (5 << 13)
        c |= mask << 16
        e(f"li t1, {c}")
        e(f"MX{arr}.CFG t1, f10")

    def ldw(arr, base, rows, cols, stride, layout_=0):
        e(f"MX{arr}.LDW {g.desc(0, base, rows, cols, stride, BF16, layout_)}")
        e(f"MX{arr}.SWAP")

    def mm(arr, acc, base, rows, cols, stride, layout_=0, td=1):
        e(f"MX{arr}.MM {acc}, {g.desc(td, base, rows, cols, stride, BF16, layout_)}")

    def cc(nm):               # C x C BF16 buffer
        return (A[nm], C, C, C * 2)

    # ---- MX1: state S0 into acc0 / acc1 (dk blocks), copy to Sbuf (BF16)
    ldw(1, *cc("I"))
    for j in (0, 1):
        e(f"MX1.ZERO acc{j}")
        mm(1, f"acc{j}", A["S0"] + j * 128, D, C, D * 2)
    cfg(1)
    for j in (0, 1):
        g.st(1, g.desc(2, A["Sbuf"] + j * 128, D, C, D * 2, BF16), f"acc{j}", "Sbuf-1")
    nch = T // C
    for c in range(nch):
        r0, p = c * C, c % 2
        Kc, Vc, Qc = (A[n] + r0 * D * 2 for n in ("K", "V", "Q"))
        L.append(f"# ---------------- chunk {c}")
        if c >= 2:
            g.need(f"O1_{c - 2}", f"Sbuf{c - 2}")     # readers of this parity's tables are done
        # core: cumulative sum of the log gates
        e(f"li a0, {A['g'] + r0 * 4}")
        e(f"li a1, {A['G']}")
        e(f"li a2, {C}")
        e("fadd.s f1, f11, f11")
        L.append(f"cs{c}:")
        for ins in ("flw f2, 0(a0)", "fadd.s f1, f1, f2", "fsw f1, 0(a1)", "addi a0, a0, 4", "addi a1, a1, 4",
                    "addi a2, a2, -1", f"bnez a2, cs{c}"):
            e(ins)
        # VPU: row-scale tables (column 2) and the column-scale vector
        e("li t2, 0")
        e(f"VLD v1, {g.desc(3, A['G'], C, 1, 4, FP32)}, t2")
        e("VMUL.F v2, v1, f10            # -G")
        e("VREDMAX f3, v2                # -G_C (log-gates are negative, G decreases)")
        e("VEXP v3, v1                   # gam")
        e(f"VST v3, {g.desc(4, A[f'STg{p}'] + 8, C, 1, 16, FP32)}, t2")
        e("VEXP v4, v2                   # 1/gam")
        e(f"VST v4, {g.desc(4, A[f'CSi{p}'], C, 1, 4, FP32)}, t2")
        e("VSUB.F v5, v2, f3             # G_C - G")
        e("VEXP v5, v5")
        e(f"VST v5, {g.desc(4, A[f'STd{p}'] + 8, C, 1, 16, FP32)}, t2")
        e(f"VLD v6, {g.desc(3, A['beta'] + r0 * 4, C, 1, 4, FP32)}, t2")
        e(f"VST v6, {g.desc(4, A[f'STb{p}'] + 8, C, 1, 16, FP32)}, t2")
        e("VMUL v6, v6, v3               # beta * gam")
        e(f"VST v6, {g.desc(4, A[f'STgb{p}'] + 8, C, 1, 16, FP32)}, t2")
        e("VBCAST v7, f3")
        e("VMUL.F v7, v7, f10            # G_C")
        e("VEXP v7, v7                   # gam_C")
        e(f"VST v7, {g.desc(4, A[f'STs{p}'] + 8, C, 1, 16, FP32)}, t2")
        e(f"VST v7, {g.desc(4, A[f'STs{p}'] + 8 + C * 16, C, 1, 16, FP32)}, t2")
        # ---- MX0: K K^T and Q K^T; gam / (1/gam) scaling, beta and the masks in the epilogue
        e("MX0.ZERO acc0")
        e("MX0.ZERO acc1")
        for j in (0, 1):
            ldw(0, Kc + j * 128, C, C, D * 2, 1)                  # weights = K_j^T
            mm(0, "acc0", Kc + j * 128, C, C, D * 2)
            mm(0, "acc1", Qc + j * 128, C, C, D * 2)
        cfg(0, rowscale=f"STgb{p}", colscale=f"CSi{p}", mask=2)
        g.st(0, g.desc(2, *cc("L"), BF16), "acc0", "L")
        cfg(0, rowscale=f"STgb{p}", colscale=f"CSi{p}", mask=2, neg=True)
        g.st(0, g.desc(2, *cc("Ln"), BF16), "acc0", "Ln")
        cfg(0, rowscale=f"STg{p}", colscale=f"CSi{p}", mask=1)
        g.st(0, g.desc(2, *cc("Aqk"), BF16), "acc1", "Aqk")
        cfg(0)
        # ---- (I + L)^-1 = (I - L)(I + L^2)...(I + L^32); squarings in acc0, product X in acc1
        ldw(0, *cc("I"))
        e("MX0.ZERO acc1")
        mm(0, "acc1", *cc("I"))
        g.need("Ln")
        mm(0, "acc1", *cc("Ln"))                                   # X = I - L
        prev, first = "L", True
        for nxt in ("P2", "P4", "P8", "P16", "P32", None):
            g.need(prev) if first else g.need(prev, f"X<{prev}")
            ldw(0, *cc(prev))
            if nxt:
                e("MX0.ZERO acc0")
                mm(0, "acc0", *cc(prev))                           # next power
            if not first:
                mm(0, "acc1", *cc("X"))                             # X += X * prev
            if nxt:
                g.st(0, g.desc(2, *cc(nxt), BF16), "acc0", nxt)
                g.st(0, g.desc(2, *cc("X"), BF16), "acc1", f"X<{nxt}")
            prev, first = nxt, False
        g.st(0, g.desc(2, *cc("Tinv"), BF16), "acc1", "Tinv")
        # ---- RHS_i = beta (V_i - gam (K S0^T)_i)
        g.need(f"Sbuf{c - 1}")
        e("MX0.ZERO acc0")
        e("MX0.ZERO acc1")
        for i in (0, 1):
            for j in (0, 1):
                ldw(0, A["Sbuf"] + i * C * D * 2 + j * 128, C, C, D * 2, 1)   # S0^T block (j, i)
                mm(0, f"acc{i}", Kc + j * 128, C, C, D * 2)
        for i in (0, 1):
            e(f"MX0.RSCALE {g.desc(6, A[f'STg{p}'], C, 4, 16, FP32)}, acc{i}")
        ldw(0, *cc("NI"))
        for i in (0, 1):
            mm(0, f"acc{i}", Vc + i * 128, C, C, D * 2)
        cfg(0, rowscale=f"STb{p}", neg=True)
        for i in (0, 1):
            g.st(0, g.desc(2, A["RHS"] + i * 128, C, C, D * 2, BF16), f"acc{i}", f"RHS{i}")
        cfg(0)
        # ---- E = Tinv RHS, and E_d = diag(gam_C / gam) E for the state update
        for i in (0, 1):
            g.need(f"RHS{i}", "Tinv")
            ldw(0, A["RHS"] + i * 128, C, C, D * 2)
            e(f"MX0.ZERO acc{i}")
            mm(0, f"acc{i}", *cc("Tinv"))
        for i in (0, 1):
            g.st(0, g.desc(2, A["E"] + i * 128, C, C, D * 2, BF16), f"acc{i}", f"E{i}")
        cfg(0, rowscale=f"STd{p}")
        for i in (0, 1):
            g.st(0, g.desc(2, A[f"Ed{p}"] + i * 128, C, C, D * 2, BF16), f"acc{i}", f"Ed{i}_{c}")
        cfg(0)
        # ---- O_i = gam (Q S0^T)_i + Aqk E_i
        e("MX0.ZERO acc0")
        e("MX0.ZERO acc1")
        for i in (0, 1):
            for j in (0, 1):
                ldw(0, A["Sbuf"] + i * C * D * 2 + j * 128, C, C, D * 2, 1)
                mm(0, f"acc{i}", Qc + j * 128, C, C, D * 2)
        for i in (0, 1):
            e(f"MX0.RSCALE {g.desc(6, A[f'STg{p}'], C, 4, 16, FP32)}, acc{i}")
        for i in (0, 1):
            g.need(f"E{i}", "Aqk")
            ldw(0, A["E"] + i * 128, C, C, D * 2)
            mm(0, f"acc{i}", *cc("Aqk"))
        for i in (0, 1):
            g.st(0, g.desc(2, A["O"] + r0 * D * 4 + i * 256, C, C, D * 4, FP32), f"acc{i}", f"O{i}_{c}")
        # ---- MX1: S = gam_C S + E_d^T K
        for j in (0, 1):
            e(f"MX1.RSCALE {g.desc(5, A[f'STs{p}'], D, 4, 16, FP32)}, acc{j}")
        g.need(f"Ed0_{c}", f"Ed1_{c}")
        for j in (0, 1):
            ldw(1, Kc + j * 128, C, C, D * 2)                       # weights = K_j (C x 64)
            mm(1, f"acc{j}", A[f"Ed{p}"], D, C, D * 2, 1, td=7)      # A = E_d^T (dv x C)
        if c < nch - 1:
            g.need(f"O0_{c}", f"O1_{c}")         # this chunk's reads of Sbuf are done
            for j in (0, 1):
                g.st(1, g.desc(2, A["Sbuf"] + j * 128, D, C, D * 2, BF16), f"acc{j}", f"Sbuf{c}")
    for j in (0, 1):
        g.st(1, g.desc(2, A["Sout"] + j * 256, D, C, D * 4, FP32), f"acc{j}", "Sout")
    g.fence()
    e("wfi")
    return "\n".join(L) + "\n", A


# ======================================================================= pipelined schedule (0.3.1)
# Semaphore roles. F_* = data ready (producer signals, first consumer waits), R_* = buffer free
# (last consumer signals, first writer waits; starts at the number of buffers).
RING = 8            # 0.3.7 (task 42): chunks of streamed input / output kept in tile SRAM
MX1_BIAS = 1.0      # merge weight of the MX1 stream (tuned in tests/benchmarks)
F_L, R_L, DONE0, DONE1, F_T, R_T, F_ED, R_ED, F_S, R_S, S_WN, S_E, S_AQK, S_P, S_X = range(1, 16)
S_TX = S_P            # 0.3.4: S_P is free (P and X share S_X); with share it marks [Tb | Tbg] stored
# 0.3.5 (task 29): credits for the shared-inverse receive slots. Wn and E alternate strictly in the MX0 stream
# (signal Wn, wait Wn, signal E, wait E), so they share one semaphore; that frees sem12, which the A-format
# w field can reach, for the credits the partner returns. S_RXF (s only) marks a partner chunk consumed here.
S_E = S_WN
S_CR = 12
S_RXF = 16
RX_SLOTS = 8
# 0.3.4 (task 27): bank skews from tune_banks(256) (bytes before each buffer); layout() uses them by default
BANK_SKEW = {"I": 128, "V": 1024, "g": 512, "Tb0": 64, "Tbg0": 1024, "L3": 64, "Wn": 192, "E": 512, "CSi1": 512, "CSb2": 512, "STs3": 192}   # 0.3.7 (task 40): tune_banks(256) with the per-cycle bank model (I kept at 128: same place as the half head; 64 was -0.01 %); 0.3.4 skews were tuned on the overlap estimate

BANK_SKEW_HALF = {"K": 192, "Ln3": 64, "Aqk3": 512, "Ed0": 64, "Sbuf0": 1024, "P2_0": 512, "P4_0": 256, "Sbuf1": 1024, "P2_1": 64, "P4_1": 512, "E": 192, "RX0": 1024, "RX4": 1024, "CSi1": 1024, "I": 128}   # 0.3.7 (task 40): tune_banks_half(256) with the per-cycle bank model; I = 128 in both layouts (I and cst sit at the same place)


def layout(T, dv=D, share=False, skew=None):
    """dv: state rows (value dim) on this tile; 0.3.3 splits a head over two tiles with dv = 64 each.
    skew (0.3.4, task 27): extra bytes (multiples of 64, one SRAM bank each) before a buffer, from tune_banks."""
    A, off = {}, 0
    skew = (BANK_SKEW if dv == D else BANK_SKEW_HALF) if skew is None else skew

    def take(name, nbytes, align=256):
        nonlocal off
        off = (off + align - 1) // align * align + skew.get(name, 0)
        A[name] = off
        off += nbytes
    take("I", C * C * 2)                        # 0.3.3: constants first, at the same place for every dv
    take("cst", 64)
    for nm in ("K", "Q"):
        take(nm, T * D * 2)
    take("V", T * dv * 2)
    take("g", T * 4); take("beta", T * 4)
    take("S0", dv * D * 2); take("O", T * dv * 4); take("Sout", dv * D * 4)
    for p in range(4):
        for nm in ("L", "Ln", "Aqk", "Tb", "Tbg"):    # Tbg right after Tb: share multicasts [Tb | Tbg] at once
            take(f"{nm}{p}", C * C * 2, align=1 if nm == "Tbg" else 256)
    for p in (0, 1):
        take(f"Ed{p}", C * dv * 2)
        take(f"Sbuf{p}", dv * D * 2)
        for nm in ("P2", "P4", "P8", "P16", "P32", "X"):
            take(f"{nm}_{p}", C * C * 2)
    take("Wn", C * D * 2)
    take("E", C * dv * 2)
    if share:                                   # 0.3.4: received inverses [Tb | Tbg] of every chunk, 8 slots
        for p in range(8):
            take(f"RX{p}", 2 * C * C * 2)
        take("CRD", 64)                         # 0.3.5 (task 29): target of the 64-byte credit message
    take("G", C * 4)
    for p in range(4):
        for nm in ("STg", "STgb", "STd"):
            take(f"{nm}{p}", C * 16)
        take(f"STs{p}", D * 16)
        for nm in ("CSi", "CSb", "CSgb"):
            take(f"{nm}{p}", C * 4)
    A["_end"] = off
    return A


def gen_prefill(T, prio=None, io=None, dv=D, share=None, skew=None):
    """share (0.3.4, task 23): dict(h = 0 / 1, mask = NOC.MCAST mask of the two tiles). The two tiles of a
    split head (dv = 64) invert alternate chunks (chunk c on tile c % 2) and multicast [Tb | Tbg] to both;
    every chunk's U, W, E, O read the received copy. Q K^T is computed on both tiles."""
    """Pipelined schedule: MX1 keeps the state (rows 0-127 of both accumulators) and inverts (I + L)
    two chunks ahead in its free tiles (acc4, acc5); MX0 computes U, W, E, O and the next K K^T.
    io: None = inputs already in tile SRAM (host put them there). io = dict of LPDDR5X addresses
    (K, V, Q, g, beta, S0, O, Sout) streams every chunk in with DMA.2D, PF chunks ahead (sem16 counts
    input DMAs, sem17 the S0 load, sem18 the final stores; 0.3.2 has 32 semaphores)."""
    assert T % C == 0 and dv in (64, 128)
    # 0.3.7 (task 42): streamed from LPDDR5X, K / Q / V / g / beta / O live in a ring of RING chunks, so the tile
    # SRAM no longer grows with T (2,048 tokens needed 3 MB); at T <= RING * C the layout is unchanged
    ring = io is not None and T > RING * C
    A = layout(RING * C if ring else T, dv, share is not None, skew)

    def slot(c):
        return c % RING if ring else c
    own = (lambda c: True) if share is None else (lambda c: c % 2 == share["h"])
    NB = dv // 64                               # 0.3.3: 64-wide blocks of the value dimension on this tile
    n = T // C
    g = Gen()
    pro = g.L                                   # prologue (before the streams)
    streams = {0: [], 1: []}                    # MX0 stream (with core and VPU work), MX1 stream
    cur = [None]
    sig = [0] * 32
    wt = [0] * 32

    def use(sx):
        cur[0] = sx
        g.L = streams[sx] if sx is not None else pro

    def e(t):
        g.e(t)
        m = t.split()[0]
        if m.startswith("MX") and cur[0] is not None:
            rows = 64
            for k, v in (("MM", 2), ("MMZ", 2)):
                pass
            est = 0
            if m.endswith((".MM", ".MMZ")):
                est = 2 * g.last_rows + 40
            elif m.endswith((".ST", ".RSCALE")):
                est = g.last_rows
            elif m.endswith(".LDW"):
                est = 16
            g.L.append(("#U", est))

    def op(t, s=None, w=None):
        if s:
            t += f", s={s}"; sig[s] += 1
        if w:
            t += f", w={w}"; wt[w] += 1
        e(t)

    TDS = {0: dict(ldw=0, mm=1, st=2, stat=3, col=2, vpu=(3, 1), rs=3), 1: dict(ldw=4, mm=5, st=6, stat=7, col=7, rs=7)}

    def D_(role, base, rows, cols, stride, dt=BF16, lay=0):
        td = TDS[cur[0] if cur[0] is not None else 1][role] if isinstance(role, str) else role
        g.last_rows = rows
        return g.desc(td, base, rows, cols, stride, dt, lay)

    def cc(nm):
        return (A[nm], C, C, C * 2)

    def ldw(arr, base, rows, cols, stride, lay=0, s=None, w=None):
        op(f"MX{arr}.LDW {D_('ldw', base, rows, cols, stride, BF16, lay)}", s, w)
        e(f"MX{arr}.SWAP")

    def mm(arr, acc, base, rows, cols, stride, lay=0, z=False, s=None, w=None, td=None):
        op(f"MX{arr}.{'MMZ' if z else 'MM'} acc{acc}, {D_('mm', base, rows, cols, stride, BF16, lay)}", s, w)

    def st(arr, acc, base, rows, cols, stride, dt=BF16, s=None, w=None):
        op(f"MX{arr}.ST {D_('st', base, rows, cols, stride, dt)}, acc{acc}", s, w)

    def cfg(arr, rowscale=None, colscale=None, neg=False, mask=0):
        c = 64 if neg else 0
        if rowscale is not None:
            td = TDS[cur[0]]["stat"]
            D_(td, A[rowscale], dv if rowscale.startswith("STs") else C, 4, 16, FP32)
            c |= (3 << 7) | (td << 9)
        if colscale is not None:
            td = TDS[cur[0]]["col"]
            D_(td, A[colscale], 1, C, C * 4, FP32)
            c |= (1 << 12) | (td << 13)
        c |= mask << 16
        e(f"li t1, {c}")
        e(f"MX{arr}.CFG t1, f10")

    def rscale(arr, acc, stat):
        e(f"MX{arr}.RSCALE {D_('rs', A[stat], dv if stat.startswith('STs') else C, 4, 16, FP32)}, acc{acc}")

    def TB(c):                                   # 0.3.4: with share, the received copy
        return cc(f"Tb{c % 4}") if share is None else (A[f"RX{c % 8}"], C, C, C * 2)

    def TBG(c):
        return cc(f"Tbg{c % 4}") if share is None else (A[f"RX{c % 8}"] + C * C * 2, C, C, C * 2)

    def kc(c):
        c = slot(c)
        return A["K"] + c * C * D * 2, A["V"] + c * C * dv * 2, A["Q"] + c * C * D * 2

    def stats(c):
        q = c % 4
        if c >= 4:
            pass
        r0 = slot(c) * C
        use(0)
        g.L.append(f"# stats for chunk {c} (slot {q})")
        e(f"li a0, {A['g'] + r0 * 4}"); e(f"li a1, {A['G']}"); e(f"li a2, {C}")
        e("fadd.s f1, f11, f11")
        g.L.append(f"cs{c}:")
        for t in ("flw f2, 0(a0)", "fadd.s f1, f1, f2", "fsw f1, 0(a1)", "addi a0, a0, 4", "addi a1, a1, 4",
                  "addi a2, a2, -1", f"bnez a2, cs{c}"):
            e(t)
        e("li t2, 0")
        e(f"VLD v1, {D_(3, A['G'], C, 1, 4, FP32)}, t2")
        e("VMUL.F v2, v1, f10")                 # -G
        e("VREDMAX f3, v2")                     # -G_C
        e("VEXP v3, v1")                        # gam
        e(f"VST v3, {D_(1, A[f'STg{q}'] + 8, C, 1, 16, FP32)}, t2")
        e("VEXP v4, v2")                        # 1/gam
        e(f"VST v4, {D_(1, A[f'CSi{q}'], C, 1, 4, FP32)}, t2")
        e("VSUB.F v5, v2, f3")                  # G_C - G
        e("VEXP v5, v5")
        e(f"VST v5, {D_(1, A[f'STd{q}'] + 8, C, 1, 16, FP32)}, t2")
        e(f"VLD v6, {D_(3, A['beta'] + r0 * 4, C, 1, 4, FP32)}, t2")
        e(f"VST v6, {D_(1, A[f'CSb{q}'], C, 1, 4, FP32)}, t2")
        e("VMUL v6, v6, v3")                    # beta * gam
        e(f"VST v6, {D_(1, A[f'STgb{q}'] + 8, C, 1, 16, FP32)}, t2")
        e(f"VST v6, {D_(1, A[f'CSgb{q}'], C, 1, 4, FP32)}, t2")
        e("VBCAST v7, f3")
        e("VMUL.F v7, v7, f10")
        e("VEXP v7, v7")                        # gam_C
        e(f"VST v7, {D_(1, A[f'STs{q}'] + 8, C, 1, 16, FP32)}, t2")
        e(f"VST v7, {D_(1, A[f'STs{q}'] + 8 + C * 16, C, 1, 16, FP32)}, t2")

    def kk(c):                                   # MX0: L, -L, Aqk of chunk c
        use(0)
        p, q = c % 4, c % 4
        Kc, _, Qc = kc(c)
        if not own(c):                           # 0.3.4: the partner inverts this chunk; only Q K^T here
            g.L.append(f"# MX0: Q K^T of chunk {c}")
            for j in (0, 1):
                ldw(0, Kc + j * 128, C, C, D * 2, 1)
                mm(0, 1, Qc + j * 128, C, C, D * 2, z=(j == 0))
            cfg(0, rowscale=f"STg{q}", colscale=f"CSi{q}", mask=1)
            st(0, 1, *cc(f"Aqk{p}"), s=S_AQK)
            cfg(0)
            return
        g.L.append(f"# MX0: K K^T, Q K^T of chunk {c}")
        for j in (0, 1):
            ldw(0, Kc + j * 128, C, C, D * 2, 1)
            mm(0, 0, Kc + j * 128, C, C, D * 2, z=(j == 0))
            mm(0, 1, Qc + j * 128, C, C, D * 2, z=(j == 0))
        cfg(0, rowscale=f"STgb{q}", colscale=f"CSi{q}", mask=2)
        st(0, 0, *cc(f"L{p}"), w=R_L)
        cfg(0, rowscale=f"STgb{q}", colscale=f"CSi{q}", mask=2, neg=True)
        st(0, 0, *cc(f"Ln{p}"), s=F_L)
        cfg(0, rowscale=f"STg{q}", colscale=f"CSi{q}", mask=1)
        st(0, 1, *cc(f"Aqk{p}"), s=S_AQK)
        cfg(0)

    def inv(cs):
        """MX1: Tb = (I+L)^-1 diag(b), Tbg = (I+L)^-1 diag(b gam) for one or two chunks. Two chains are
        interleaved step by step (tiles acc4/acc5 and acc6/acc7), so one chain computes while the other waits."""
        use(1)
        g.L.append(f"# MX1: inverses for chunks {cs}")
        ch = [(c, c % 4, k, 4 + 2 * k, 5 + 2 * k) for k, c in enumerate(cs)]     # chunk, slot, chain, power tile, X tile
        ldw(1, *cc("I"))
        for c, q, k, tp, tx in ch:
            mm(1, tx, *cc("I"), z=True)
            mm(1, tx, *cc(f"Ln{q}"), w=F_L)                     # X = I - L
        for c, q, k, tp, tx in ch:
            ldw(1, *cc(f"L{q}"))
            mm(1, tp, *cc(f"L{q}"), z=True, s=R_L)              # P2 = L L
            st(1, tp, *cc(f"P2_{k}"))
            st(1, tx, *cc(f"X_{k}"), s=S_X)                    # 0.3.4: the drain is in order, one semaphore for both
        for cur, nxt in (("P2", "P4"), ("P4", "P8"), ("P8", "P16"), ("P16", "P32"), ("P32", None)):
            for c, q, k, tp, tx in ch:
                ldw(1, *cc(f"{cur}_{k}"), w=S_X)
                if nxt:
                    mm(1, tp, *cc(f"{cur}_{k}"), z=True)
                mm(1, tx, *cc(f"X_{k}"))                        # X += X P
                if nxt:
                    st(1, tp, *cc(f"{nxt}_{k}"))
                    st(1, tx, *cc(f"X_{k}"), s=S_X)
        for c, q, k, tp, tx in ch:
            cfg(1, colscale=f"CSb{q}")
            st(1, tx, *cc(f"Tb{q}"), w=R_T)
            cfg(1, colscale=f"CSgb{q}")
            if share is None:
                st(1, tx, *cc(f"Tbg{q}"), s=F_T)
            else:                                # 0.3.4: [Tb | Tbg] to both tiles; F_T is raised on each
                st(1, tx, *cc(f"Tbg{q}"), s=S_TX)
                if c >= RX_SLOTS:                # 0.3.5 (task 29): the partner has freed slot RX[c % 8]
                    e(f"SEM.WAIT sem{S_CR}"); wt[S_CR] += 1
                op(f"NOC.MCAST {D_(6, A[f'RX{c % 8}'], 2 * C, C, C * 2)}, {D_(5, A[f'Tb{q}'], 2 * C, C, C * 2)}", F_T, S_TX)   # MX1-stream registers
        cfg(1)

    def uweo(c):                                 # MX0: U, W, E, O of chunk c
        use(0)
        p, q = c % 4, c % 4
        Kc, Vc, Qc = kc(c)
        sp = (c - 1) % 2
        g.L.append(f"# MX0: U, W, E, O of chunk {c}")
        for i in range(NB):
            ldw(0, Vc + i * 128, C, C, dv * 2)
            mm(0, 2 + i, *TB(c), z=True, w=F_T if i == 0 else None)           # U_i = Tb V_i
        ldw(0, Kc, C, C, D * 2)
        mm(0, 6, *TBG(c), z=True)                               # W_0 = Tbg K_0
        ldw(0, Kc + 128, C, C, D * 2)
        mm(0, 7, *TBG(c), z=True, s=R_T if own(c) else S_RXF)
        cfg(0, neg=True)
        st(0, 6, A["Wn"], C, C, D * 2)
        st(0, 7, A["Wn"] + 128, C, C, D * 2, s=S_WN)
        cfg(0)
        first = True
        for i in range(NB):
            for j in (0, 1):
                last = (i == NB - 1 and j == 1)
                ldw(0, A[f"Sbuf{sp}"] + i * C * D * 2 + j * 128, C, C, D * 2, 1,
                    w=F_S if first else None, s=R_S if last else None)
                mm(0, 2 + i, A["Wn"] + j * 128, C, C, D * 2, w=S_WN if first else None)   # E = U - W S0^T
                mm(0, 4 + i, Qc + j * 128, C, C, D * 2, z=(j == 0))                         # Q S0^T
                first = False
        for i in range(NB):
            st(0, 2 + i, A["E"] + i * 128, C, C, dv * 2, s=S_E if i == NB - 1 else None)
        cfg(0, rowscale=f"STd{q}")
        for i in range(NB):
            st(0, 2 + i, A[f"Ed{c % 2}"] + i * 128, C, C, dv * 2, w=R_ED if i == 0 else None, s=F_ED if i == NB - 1 else None)
        cfg(0)
        for i in range(NB):
            rscale(0, 4 + i, f"STg{q}")
        for i in range(NB):
            ldw(0, A["E"] + i * 128, C, C, dv * 2, w=S_E if i == 0 else None)
            mm(0, 4 + i, *cc(f"Aqk{p}"), w=S_AQK if i == 0 else None)
        r0 = slot(c) * C
        for i in range(NB):
            st(0, 4 + i, A["O"] + r0 * dv * 4 + i * 256, C, C, dv * 4, FP32, s=DONE0 if i == NB - 1 else None)
        if not own(c):                           # 0.3.5 (task 29): slot RX[c % 8] was read long ago (the E chain followed): tell the partner
            e(f"SEM.WAIT sem{S_RXF}"); wt[S_RXF] += 1
            e(f"NOC.SEND {D_(3, A['CRD'] + share['peer_base'], 1, 32, 64)}, {D_(2, A['CRD'], 1, 32, 64)}, s={S_CR}")

    def state(c):                                # MX1: S = gam_C S + E_d^T K
        use(1)
        p, q = c % 2, c % 4
        Kc, _, _ = kc(c)
        g.L.append(f"# MX1: state update, chunk {c}")
        rscale(1, 0, f"STs{q}")
        rscale(1, 1, f"STs{q}")
        ldw(1, Kc, C, C, D * 2)
        mm(1, 0, A[f"Ed{p}"], dv, C, dv * 2, 1, w=F_ED)
        ldw(1, Kc + 128, C, C, D * 2)
        mm(1, 1, A[f"Ed{p}"], dv, C, dv * 2, 1, s=R_ED)
        if c < n - 1:
            st(1, 0, A[f"Sbuf{p}"], dv, C, D * 2, w=R_S, s=DONE1)
            st(1, 1, A[f"Sbuf{p}"] + 128, dv, C, D * 2, s=F_S)
        else:
            st(1, 0, A["Sout"], dv, C, D * 4, FP32)
            st(1, 1, A["Sout"] + 256, dv, C, D * 4, FP32, s=DONE1)

    PF = 2                                       # chunks of input prefetched ahead (the DMA queue is 8 deep)
    OL = 2                                       # O of chunk c is stored after U/W/E/O of chunk c + OL
    SEM_IN, SEM_S0, SEM_OUT = 16, 17, 18
    dmas = [0]
    done_out = set()

    def dma(dst, src, rows, cols, stride_d, stride_s, dt, s=None):
        tdd = D_(0, dst, rows, cols, stride_d, dt)
        tds = D_(1, src, rows, cols, stride_s, dt)
        op(f"DMA.2D {tdd}, {tds}", s)
        dmas[0] += 1

    def io_load(x):                              # input rows of chunk x: K, V, Q (BF16), g, beta (FP32)
        r0, a0 = x * C, slot(x) * C
        for nm in ("g", "beta"):                 # in order of first use: stats, K K^T / Q K^T, U
            dma(A[nm] + a0 * 4, io[nm] + r0 * 4, 1, C, C * 4, C * 4, FP32, s=SEM_IN)
        for nm in ("K", "Q", "V"):            # 0.3.3: V is dv wide here, D wide in LPDDR5X (io["V"] points at this tile's columns)
            w_ = dv if nm == "V" else D
            dma(A[nm] + a0 * w_ * 2, io[nm] + r0 * D * 2, C, w_, w_ * 2, D * 2, BF16, s=SEM_IN)

    def io_in(x):                                # wait for chunk x, then prefetch chunk x + PF
        if io is None:
            return
        use(0)
        for _ in range(5):
            e(f"SEM.WAIT sem{SEM_IN}"); wt[SEM_IN] += 1
        for y in (range(1, PF + 1) if x == 0 else [x + PF]):
            if y < n:
                io_load(y)

    def io_out(x):                               # O rows of chunk x are final (DONE0 seen): store them
        if io is None:
            return
        r0 = x * C
        done_out.add(x)
        dma(io["O"] + r0 * D * 4, A["O"] + slot(x) * C * dv * 4, C, dv, D * 4, dv * 4, FP32, s=SEM_OUT)

    use(None)
    pro.append(f"# xcc gdn_prefill (pipelined, 0.3.1): one Gated DeltaNet head, {T} tokens, chunks of {C}, d = {D}")
    e(f"li a6, {A['cst']}")
    e("flw f10, 0(a6)")
    e("flw f11, 4(a6)")
    for r, k in ((R_L, 4), (R_T, 4 if share is None else 2), (R_ED, 2), (R_S, 2)) + (((S_CR, RX_SLOTS // 2),) if share is not None else ()):
        for _ in range(k):                       # 0.3.5: with share only own chunks use Tb[c % 4], so 2 credits
            e(f"SEM.SIGNAL sem{r}")
        sig[r] += k
    if share is not None:                        # 0.3.5 (task 29): every own chunk comes back as one credit
        sig[S_CR] += sum(1 for c in range(n) if own(c))
    if io is not None:
        io_load(0)
        dma(A["S0"], io["S0"], dv, D, D * 2, D * 2, BF16, s=SEM_S0)
    use(1)
    if io is not None:
        e(f"SEM.WAIT sem{SEM_S0}"); wt[SEM_S0] += 1
    ldw(1, *cc("I"))
    for j in (0, 1):
        mm(1, j, A["S0"] + j * 128, dv, C, D * 2, z=True)
    cfg(1)
    st(1, 0, A["Sbuf1"], dv, C, D * 2, w=R_S)
    st(1, 1, A["Sbuf1"] + 128, dv, C, D * 2, s=F_S)
    first = list(range(min(2, n)))
    if share is not None:
        e(f"li t0, {share['mask']}")
        e("csrw xcry_mcast, t0")
    for c in first:
        io_in(c)
        stats(c)
        kk(c)
    def inv_share(cs):
        if [x for x in cs if own(x)]:
            inv([x for x in cs if own(x)])
        for x in cs:                             # merge order: the partner's multicast of chunk x arrives about now
            if not own(x):
                use(1)
                g.L.append(f"# partner inverse of chunk {x} (F_T, s={F_T})")
    inv_share(first)
    for c in range(n):
        uweo(c)
        if io is not None and c >= OL:           # O of chunk c - OL is final: store it
            use(0)
            e(f"SEM.WAIT sem{DONE0}"); wt[DONE0] += 1
            io_out(c - OL)
        state(c)
        if c % 2 == 0 and c + 2 < n:
            nxt = [x for x in (c + 2, c + 3) if x < n]
            for x in nxt:
                use(0)
                if x >= 4:               # stats / L slot x % 4 was used by chunk x-4: wait until it is done
                    if io is None:       # (with io, DONE0 of chunk x-4 was already taken by its O store)
                        e(f"SEM.WAIT sem{DONE0}"); wt[DONE0] += 1
                    e(f"SEM.WAIT sem{DONE1}"); wt[DONE1] += 1
                io_in(x)
                stats(x)
                kk(x)
            inv_share(nxt)
    # merge the two streams in estimated time order (each keeps its own order)
    def units(lst):
        out, curu = [], []
        for x in lst:
            if isinstance(x, tuple):
                out.append((curu, x[1])); curu = []
            else:
                curu.append(x)
        if curu:
            out.append((curu, 0))
        return out
    import re
    U = [units(streams[0]), units(streams[1])]
    for k in (0, 1):                     # tag every line with its unit for profile-guided merging
        for i, (lines, _) in enumerate(U[k]):
            for j, ln in enumerate(lines):
                lines[j] = ln + (" " if "#" in ln else "  # ") + f"@u{k}.{i}"
    T_ = [0.0, 0.0]
    I_ = [0, 0]
    emitted = [0] * 32
    for line in pro:
        for m in re.finditer(r"SEM\.SIGNAL sem(\d+)|s=(\d+)", line):
            emitted[int(m.group(1) or m.group(2))] += 1
    waited = [0] * 32
    out = list(pro)

    def needs(lines):
        req = []
        for ln in lines:
            for m in re.finditer(r"w=(\d+)|SEM\.WAIT sem(\d+)", ln):
                req.append(int(m.group(1) or m.group(2)))
        return req

    def blocked(k):
        cnt = {}
        for r in needs(U[k][I_[k]][0]):
            cnt[r] = cnt.get(r, 0) + 1
            if waited[r] + cnt[r] > emitted[r]:
                return True
        return False

    def take(k):
        lines, est = U[k][I_[k]]
        for r in needs(lines):
            waited[r] += 1
        for ln in lines:
            for m in re.finditer(r"s=(\d+)", ln):
                emitted[int(m.group(1))] += 1
        out.extend(lines); T_[k] += est; I_[k] += 1
    while I_[0] < len(U[0]) or I_[1] < len(U[1]):
        ok = [I_[k] < len(U[k]) and not blocked(k) for k in (0, 1)]
        if ok[0] and ok[1] and prio is not None:
            take(0 if prio.get((0, I_[0]), 1e18) <= prio.get((1, I_[1]), 1e18) else 1)
        elif ok[0] and ok[1]:
            take(0 if T_[0] <= T_[1] * MX1_BIAS else 1)
        elif ok[0] or ok[1]:
            take(0 if ok[0] else 1)
        else:
            raise RuntimeError("generator: both streams wait for each other")
    g.L = out
    if io is not None:                           # O of the last chunks: store each as soon as it is final
        use(None); g.L = out
        for x in [x for x in range(n) if x not in done_out]:
            g.L.append(f"    SEM.WAIT sem{DONE0}"); wt[DONE0] += 1
            dma(io["O"] + x * C * D * 4, A["O"] + slot(x) * C * dv * 4, C, dv, D * 4, dv * 4, FP32, s=SEM_OUT)
    g.L.append("    FENCE.ACC")
    for r in range(1, 32):
        for _ in range(sig[r] - wt[r]):
            g.L.append(f"    SEM.WAIT sem{r}")
    if io is not None:                           # final state to LPDDR5X
        dma(io["Sout"], A["Sout"], dv, D, D * 4, D * 4, FP32, s=SEM_OUT)
        g.L.append(f"    SEM.WAIT sem{SEM_OUT}")
    g.L.append("    wfi")
    return "\n".join(g.L) + "\n", A


def reference(S0, k, v, q, g, beta):
    S = S0.astype(np.float64)
    O = []
    for t in range(len(g)):
        a = np.exp(np.float64(g[t]))
        S = a * S @ (np.eye(S.shape[1]) - beta[t] * np.outer(k[t], k[t])) + beta[t] * np.outer(v[t], k[t])
        O.append(S @ q[t])
    return np.array(O), S


def run_prefill(T=256, seed=5, timing=None, basic=False, prio=None, skew=None):
    """Assemble, run, compare with the float64 recurrence. Returns dict with cycles and errors."""
    import xcrysim as X
    from xcrysim import fp
    rng = np.random.default_rng(seed)
    S0 = fp.round_to(rng.standard_normal((D, D)) * 0.05, fp.BF16)
    k = rng.standard_normal((T, D)); k /= np.linalg.norm(k, axis=1, keepdims=True); k = fp.round_to(k, fp.BF16)
    v = fp.round_to(rng.standard_normal((T, D)), fp.BF16)
    q = fp.round_to(rng.standard_normal((T, D)) / np.sqrt(D), fp.BF16)
    gl = np.log(rng.uniform(0.85, 0.999, T)).astype(np.float32)
    beta = rng.uniform(0.1, 0.9, T).astype(np.float32)
    src, A = gen_prefill_basic(T) if basic else gen_prefill(T, prio, skew=skew)
    prog = X.assemble(src)
    chip = X.Chip([prog], timing=timing, trace=True)

    def put(addr, arr, dt):
        chip.mem.put(addr, fp.to_bytes(np.asarray(arr, np.float32).reshape(-1), dt))
    for nm, arr in (("K", k), ("V", v), ("Q", q), ("S0", S0)):
        put(A[nm], arr, fp.BF16)
    put(A["g"], gl, fp.FP32); put(A["beta"], beta, fp.FP32)
    put(A["I"], np.eye(C), fp.BF16)
    if "NI" in A:
        put(A["NI"], -np.eye(C), fp.BF16)
    put(A["cst"], np.array([-1.0, 0.0]), fp.FP32)
    cyc = chip.run()
    O = fp.from_bytes(chip.mem.get(A["O"], T * D * 4), fp.FP32, T * D).reshape(T, D)
    S = fp.from_bytes(chip.mem.get(A["Sout"], D * D * 4), fp.FP32, D * D).reshape(D, D)
    Or, Sr = reference(S0, k, v, q, gl, beta)
    eo = float(np.max(np.abs(O - Or)) / np.max(np.abs(Or)))
    es = float(np.max(np.abs(S - Sr)) / np.max(np.abs(Sr)))
    rep = chip.report()
    tl = rep["tiles"][0] if rep.get("tiles") else {}
    flops_rec = 8 * D * D * T                    # model's count: 8 FLOP per state element per token
    return dict(T=T, cycles=cyc, per_token=cyc / T, err_o=eo, err_s=es, chip=chip, sram=A["_end"],
                instr=len(src.splitlines()), model_factor=(cyc / T) * 2 * 2 * 4096 / (8 * D * D), report=tl)


def profile(chip):
    """Observed start time of every tagged unit (earliest op of the unit) from a traced run."""
    import re
    obs = {}
    for st, _, txt in chip.text_log:
        m = re.search(r"@u(\d)\.(\d+)", txt or "")
        if m:
            key = (int(m.group(1)), int(m.group(2)))
            obs[key] = min(obs.get(key, st), st)
    # units without a traced op inherit the time of the previous unit of their stream
    for k in (0, 1):
        last = 0
        for i in range(max([j for (kk, j) in obs if kk == k] + [0]) + 1):
            if (k, i) in obs:
                last = obs[(k, i)]
            else:
                obs[(k, i)] = last
    return obs


def tune_prefill(T=512, iters=4, seed=5, timing=None, shift=0.0, skew=None):
    """Profile-guided merge: run, read each unit's start time, re-merge by it; keep the best."""
    best = run_prefill(T, seed, timing, skew=skew)
    best["prio"] = None
    r = best
    for _ in range(iters):
        pr = profile(r["chip"])
        if shift:
            pr = {k: v - (shift if k[0] == 1 else 0) for k, v in pr.items()}
        r = run_prefill(T, seed, timing, prio=pr, skew=skew)
        r["prio"] = pr
        if r["cycles"] < best["cycles"]:
            best = r
    return best


def _peer_base(t):
    from xcrysim.machine import REMOTE_BASE, REMOTE_STRIDE
    return REMOTE_BASE + t * REMOTE_STRIDE


def run_split(T=512, seed=5, timing=None, prios=(None, None), share=False, skew=None):
    """0.3.3 (task 17): one head on two tiles, each with half of the value dimension (dv = 64): the state
    rows are independent. Both tiles compute K K^T and the inverse (duplicated); U, E, O and the state halve."""
    import xcrysim as X
    from xcrysim import fp
    rng = np.random.default_rng(seed)
    S0 = fp.round_to(rng.standard_normal((D, D)) * 0.05, fp.BF16)
    k = rng.standard_normal((T, D)); k /= np.linalg.norm(k, axis=1, keepdims=True); k = fp.round_to(k, fp.BF16)
    v = fp.round_to(rng.standard_normal((T, D)), fp.BF16)
    q = fp.round_to(rng.standard_normal((T, D)) / np.sqrt(D), fp.BF16)
    gl = np.log(rng.uniform(0.85, 0.999, T)).astype(np.float32)
    beta = rng.uniform(0.1, 0.9, T).astype(np.float32)
    progs, As = [], []
    for h in (0, 1):
        src, A = gen_prefill(T, prios[h], dv=64, skew=skew, share=dict(h=h, mask=0b11, peer_base=_peer_base(1 - h)) if share else None)
        progs.append(X.assemble(src)); As.append(A)
    chip = X.Chip(progs, timing=timing, trace=True)
    for h, A in enumerate(As):
        def put(addr, arr, dt):
            chip.mem.put(addr, fp.to_bytes(np.asarray(arr, np.float32).reshape(-1), dt), h)
        put(A["K"], k, fp.BF16); put(A["Q"], q, fp.BF16)
        put(A["V"], v[:, h * 64:(h + 1) * 64], fp.BF16); put(A["S0"], S0[h * 64:(h + 1) * 64], fp.BF16)
        put(A["g"], gl, fp.FP32); put(A["beta"], beta, fp.FP32)
        put(A["I"], np.eye(C), fp.BF16)
        put(A["cst"], np.array([-1.0, 0.0]), fp.FP32)
    cyc = chip.run()
    O = np.concatenate([fp.from_bytes(chip.mem.get(A["O"], T * 64 * 4, h), fp.FP32, T * 64).reshape(T, 64)
                        for h, A in enumerate(As)], 1)
    S = np.concatenate([fp.from_bytes(chip.mem.get(A["Sout"], 64 * D * 4, h), fp.FP32, 64 * D).reshape(64, D)
                        for h, A in enumerate(As)], 0)
    Or, Sr = reference(S0, k, v, q, gl, beta)
    return dict(T=T, cycles=cyc, per_token=cyc / T, err_o=float(np.max(np.abs(O - Or)) / np.max(np.abs(Or))),
                err_s=float(np.max(np.abs(S - Sr)) / np.max(np.abs(Sr))), chip=chip,
                mx_busy=[tl.stats["mx_busy"] for tl in chip.tiles[:2]])


def tune_split(T=512, iters=4, seed=5, timing=None, share=False):
    """Profile-guided merge for run_split (both tiles run the same schedule)."""
    best = r = run_split(T, seed, timing, share=share)
    for _ in range(iters):
        pr = profile(r["chip"])
        r = run_split(T, seed, timing, prios=(pr, pr), share=share)
        if r["cycles"] < best["cycles"]:
            best = r
    return best


def tune_banks(T=256, seed=5, timing=None, cands=(0, 64, 128, 192, 256, 512, 1024), rounds=1):
    """0.3.4 (task 27): bank pass for the prefill layout, guided by the simulator's bank-conflict counter
    (xcry_hpm7): for every buffer in turn keep the skew (bytes before it) that gives the fewest conflict cycles,
    then the fewest cycles. Returns (skew, conflicts before, conflicts after)."""
    names = [k for k in layout(T) if not k.startswith("_")]

    def score(sk):
        r = run_prefill(T, seed, timing, skew=sk)
        return r["chip"].tiles[0].stats["bank_conflict"], r["cycles"]
    best, sk = score({}), {}
    first = best
    for _ in range(rounds):
        for nm in names:
            for c in cands[1:]:
                trial = dict(sk, **{nm: c})
                sc = score(trial)
                if sc < best:
                    best, sk = sc, trial
    return sk, first, best


def tune_banks_half(T=256, seed=5, timing=None, share=True):
    """0.3.5 (task 30): bank pass for the half head (dv = 64) with the shared inverse."""
    from banks import tune_skew
    fixed = {k: BANK_SKEW[k] for k in ("I", "cst") if k in BANK_SKEW}   # I and cst sit at the same place in
    names = [k for k in layout(T, 64, share) if not k.startswith("_") and k not in ("I", "cst")]   # both layouts

    def score(sk):
        r = run_split(T, seed, timing, share=share, skew=dict(sk, **fixed))
        return sum(tl.stats["bank_conflict"] for tl in r["chip"].tiles[:2]), r["cycles"]
    sk, a, b = tune_skew(names, score)
    return dict(sk, **fixed), a, b
