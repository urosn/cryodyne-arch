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
FIELDS = ("base", "rows", "cols", "stride", "dt", "layout")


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
        want = dict(base=base, rows=rows, cols=cols, stride=stride, dt=dt, layout=layout)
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
F_L, R_L, DONE0, DONE1, F_T, R_T, F_ED, R_ED, F_S, R_S, S_WN, S_E, S_AQK, S_P, S_X = range(1, 16)


def layout(T):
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
    take("I", C * C * 2)
    for p in (0, 1):
        for nm in ("L", "Ln", "Aqk", "Tb", "Tbg"):
            take(f"{nm}{p}", C * C * 2)
        take(f"Ed{p}", C * D * 2)
        take(f"Sbuf{p}", D * D * 2)
    for nm in ("P2", "P4", "P8", "P16", "P32", "X"):
        take(nm, C * C * 2)
    for nm in ("Wn", "E"):
        take(nm, C * D * 2)
    take("G", C * 4)
    for p in range(4):
        for nm in ("STg", "STgb", "STd"):
            take(f"{nm}{p}", C * 16)
        take(f"STs{p}", D * 16)
        for nm in ("CSi", "CSb", "CSgb"):
            take(f"{nm}{p}", C * 4)
    take("cst", 64)
    A["_end"] = off
    return A


def gen_prefill(T):
    """Pipelined schedule: MX1 keeps the state (rows 0-127 of both accumulators) and inverts (I + L)
    two chunks ahead in its free tiles (acc4, acc5); MX0 computes U, W, E, O and the next K K^T."""
    assert T % C == 0
    A = layout(T)
    n = T // C
    g = Gen()
    pro = g.L                                   # prologue (before the streams)
    streams = {0: [], 1: []}                    # MX0 stream (with core and VPU work), MX1 stream
    cur = [None]
    sig = [0] * 16
    wt = [0] * 16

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
            D_(td, A[rowscale], D if rowscale.startswith("STs") else C, 4, 16, FP32)
            c |= (3 << 7) | (td << 9)
        if colscale is not None:
            td = TDS[cur[0]]["col"]
            D_(td, A[colscale], 1, C, C * 4, FP32)
            c |= (1 << 12) | (td << 13)
        c |= mask << 16
        e(f"li t1, {c}")
        e(f"MX{arr}.CFG t1, f10")

    def rscale(arr, acc, stat):
        e(f"MX{arr}.RSCALE {D_('rs', A[stat], D if stat.startswith('STs') else C, 4, 16, FP32)}, acc{acc}")

    def kc(c):
        return tuple(A[nm] + c * C * D * 2 for nm in ("K", "V", "Q"))

    def stats(c):
        q = c % 4
        if c >= 4:
            pass
        r0 = c * C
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
        p, q = c % 2, c % 4
        Kc, _, Qc = kc(c)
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

    def inv(c):                                  # MX1: Tb = (I+L)^-1 diag(b), Tbg = (I+L)^-1 diag(b gam)
        use(1)
        p, q = c % 2, c % 4
        g.L.append(f"# MX1: inverse for chunk {c}")
        ldw(1, *cc("I"))
        mm(1, 5, *cc("I"), z=True)
        mm(1, 5, *cc(f"Ln{p}"), w=F_L)                          # X = I - L
        ldw(1, *cc(f"L{p}"))
        mm(1, 4, *cc(f"L{p}"), z=True, s=R_L)                  # P2 = L L
        st(1, 4, *cc("P2"), s=S_P)
        st(1, 5, *cc("X"), s=S_X)
        for cur, nxt in (("P2", "P4"), ("P4", "P8"), ("P8", "P16"), ("P16", "P32"), ("P32", None)):
            ldw(1, *cc(cur), w=S_P)
            if nxt:
                mm(1, 4, *cc(cur), z=True)
            mm(1, 5, *cc("X"), w=S_X)                           # X += X P
            if nxt:
                st(1, 4, *cc(nxt), s=S_P)
                st(1, 5, *cc("X"), s=S_X)
        cfg(1, colscale=f"CSb{q}")
        st(1, 5, *cc(f"Tb{p}"), w=R_T)
        cfg(1, colscale=f"CSgb{q}")
        st(1, 5, *cc(f"Tbg{p}"), s=F_T)
        cfg(1)

    def uweo(c):                                 # MX0: U, W, E, O of chunk c
        use(0)
        p, q = c % 2, c % 4
        Kc, Vc, Qc = kc(c)
        sp = (c - 1) % 2
        g.L.append(f"# MX0: U, W, E, O of chunk {c}")
        ldw(0, Vc, C, C, D * 2)
        mm(0, 2, *cc(f"Tb{p}"), z=True, w=F_T)                  # U_0 = Tb V_0
        ldw(0, Vc + 128, C, C, D * 2)
        mm(0, 3, *cc(f"Tb{p}"), z=True)
        ldw(0, Kc, C, C, D * 2)
        mm(0, 6, *cc(f"Tbg{p}"), z=True)                        # W_0 = Tbg K_0
        ldw(0, Kc + 128, C, C, D * 2)
        mm(0, 7, *cc(f"Tbg{p}"), z=True, s=R_T)
        cfg(0, neg=True)
        st(0, 6, A["Wn"], C, C, D * 2)
        st(0, 7, A["Wn"] + 128, C, C, D * 2, s=S_WN)
        cfg(0)
        first = True
        for i in (0, 1):
            for j in (0, 1):
                last = (i == 1 and j == 1)
                ldw(0, A[f"Sbuf{sp}"] + i * C * D * 2 + j * 128, C, C, D * 2, 1,
                    w=F_S if first else None, s=R_S if last else None)
                mm(0, 2 + i, A["Wn"] + j * 128, C, C, D * 2, w=S_WN if first else None)   # E = U - W S0^T
                mm(0, 4 + i, Qc + j * 128, C, C, D * 2, z=(j == 0))                         # Q S0^T
                first = False
        st(0, 2, A["E"], C, C, D * 2)
        st(0, 3, A["E"] + 128, C, C, D * 2, s=S_E)
        cfg(0, rowscale=f"STd{q}")
        st(0, 2, A[f"Ed{p}"], C, C, D * 2, w=R_ED)
        st(0, 3, A[f"Ed{p}"] + 128, C, C, D * 2, s=F_ED)
        cfg(0)
        rscale(0, 4, f"STg{q}")
        rscale(0, 5, f"STg{q}")
        ldw(0, A["E"], C, C, D * 2, w=S_E)
        mm(0, 4, *cc(f"Aqk{p}"), w=S_AQK)
        ldw(0, A["E"] + 128, C, C, D * 2)
        mm(0, 5, *cc(f"Aqk{p}"))
        r0 = c * C
        st(0, 4, A["O"] + r0 * D * 4, C, C, D * 4, FP32)
        st(0, 5, A["O"] + r0 * D * 4 + 256, C, C, D * 4, FP32, s=DONE0)

    def state(c):                                # MX1: S = gam_C S + E_d^T K
        use(1)
        p, q = c % 2, c % 4
        Kc, _, _ = kc(c)
        g.L.append(f"# MX1: state update, chunk {c}")
        rscale(1, 0, f"STs{q}")
        rscale(1, 1, f"STs{q}")
        ldw(1, Kc, C, C, D * 2)
        mm(1, 0, A[f"Ed{p}"], D, C, D * 2, 1, w=F_ED)
        ldw(1, Kc + 128, C, C, D * 2)
        mm(1, 1, A[f"Ed{p}"], D, C, D * 2, 1, s=R_ED)
        if c < n - 1:
            st(1, 0, A[f"Sbuf{p}"], D, C, D * 2, w=R_S, s=DONE1)
            st(1, 1, A[f"Sbuf{p}"] + 128, D, C, D * 2, s=F_S)
        else:
            st(1, 0, A["Sout"], D, C, D * 4, FP32)
            st(1, 1, A["Sout"] + 256, D, C, D * 4, FP32, s=DONE1)

    use(None)
    pro.append(f"# xcc gdn_prefill (pipelined, 0.3.1): one Gated DeltaNet head, {T} tokens, chunks of {C}, d = {D}")
    e(f"li a6, {A['cst']}")
    e("flw f10, 0(a6)")
    e("flw f11, 4(a6)")
    for r in (R_L, R_T, R_ED, R_S):
        e(f"SEM.SIGNAL sem{r}"); e(f"SEM.SIGNAL sem{r}"); sig[r] += 2
    use(1)
    ldw(1, *cc("I"))
    for j in (0, 1):
        mm(1, j, A["S0"] + j * 128, D, C, D * 2, z=True)
    cfg(1)
    st(1, 0, A["Sbuf1"], D, C, D * 2, w=R_S)
    st(1, 1, A["Sbuf1"] + 128, D, C, D * 2, s=F_S)
    for c in range(min(2, n)):
        stats(c)
        kk(c)
        inv(c)
    for c in range(n):
        uweo(c)
        state(c)
        if c + 2 < n:
            use(0)
            if c >= 2:                   # stats slot (c+2) % 4 was used by chunk c-2: wait until it is done
                e(f"SEM.WAIT sem{DONE0}"); wt[DONE0] += 1
                e(f"SEM.WAIT sem{DONE1}"); wt[DONE1] += 1
            stats(c + 2)
            kk(c + 2)
            inv(c + 2)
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
    T_ = [0.0, 0.0]
    I_ = [0, 0]
    emitted = [0] * 16
    for line in pro:
        for m in re.finditer(r"SEM\.SIGNAL sem(\d+)", line):
            emitted[int(m.group(1))] += 1
    waited = [0] * 16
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
        if ok[0] and ok[1]:
            take(0 if T_[0] <= T_[1] else 1)
        elif ok[0] or ok[1]:
            take(0 if ok[0] else 1)
        else:
            raise RuntimeError("generator: both streams wait for each other")
    g.L = out
    use_none = None
    g.L.append("    FENCE.ACC")
    for r in range(1, 16):
        for _ in range(sig[r] - wt[r]):
            g.L.append(f"    SEM.WAIT sem{r}")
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


def run_prefill(T=256, seed=5, timing=None, basic=False):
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
    src, A = (gen_prefill_basic if basic else gen_prefill)(T)
    prog = X.assemble(src)
    chip = X.Chip([prog], timing=timing)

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
