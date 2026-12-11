"""Operand precision of the chunked Gated DeltaNet prefill, per array (NumPy model, xcc 0.3.2).

Same procedure as gdn_prefill (WY form, C = 64, (I+L)^-1 by the product of (I + L^(2^k))), with
every matrix product rounding its two operands to a chosen format and accumulating in FP32/float64.
The products are grouped by the array that runs them in the pipelined schedule:
  MX0: K K^T and Q K^T (kk), U, W, E, O (uweo)        MX1: the inversion chain (inv), the state update (state)
Formats: fp32, bf16, fp8 (E4M3 with a per-tensor scale), fp8x3 (each operand split into FP8 hi + FP8 lo,
three products hi*hi + hi*lo + lo*hi: BF16 run on an FP8-only array in software, 3 passes).
"""
import numpy as np

import xcrysim.fp as fp

C, D = 64, 128


def rnd(x, f):
    x = np.asarray(x, np.float64)
    if f == "fp32":
        return x.astype(np.float32).astype(np.float64)
    if f == "bf16":
        return fp.round_to(x.astype(np.float32), fp.BF16).astype(np.float64)
    if f == "fp8":
        m = np.max(np.abs(x))
        s = 448.0 / m if m > 0 else 1.0
        return fp.round_to((x * s).astype(np.float32), fp.FP8E4M3).astype(np.float64) / s
    raise ValueError(f)


def _same_scale(x, xh):
    m = np.max(np.abs(x))
    sc = 448.0 / m if m > 0 else 1.0
    return fp.round_to(((x - xh) * sc).astype(np.float32), fp.FP8E4M3).astype(np.float64) / sc


def mm(a, b, f):
    if f in ("fp8x3", "fp8x3s"):
        ah, bh = rnd(a, "fp8"), rnd(b, "fp8")
        if f == "fp8x3":                         # lo parts with their own per-tensor scale
            al, bl = rnd(a - ah, "fp8"), rnd(b - bh, "fp8")
        else:                                    # lo parts share the hi scale (one accumulator, one epilogue scale)
            al, bl = _same_scale(a, ah), _same_scale(b, bh)
        return ah @ bh + ah @ bl + al @ bh
    return rnd(a, f) @ rnd(b, f)


def chunked(S0, k, v, q, g, beta, prec):
    """prec: dict group -> format. Returns O (T x D), final S (D x D)."""
    S = S0.astype(np.float64)
    T = len(g)
    O = np.zeros((T, D))
    for c0 in range(0, T, C):
        K, V, Q = k[c0:c0 + C], v[c0:c0 + C], q[c0:c0 + C]
        G = np.cumsum(g[c0:c0 + C].astype(np.float64))
        gam = np.exp(G)
        b = beta[c0:c0 + C].astype(np.float64)
        KK = mm(K, K.T, prec["kk"])
        L = np.tril(KK * (b * gam)[:, None] / gam[None, :], -1)
        X = np.eye(C) - L
        P = L
        for _ in range(5):                      # (I - L)(I + L^2)(I + L^4)...(I + L^32)
            P = mm(P, P, prec["inv"])
            X = mm(X, np.eye(C) + P, prec["inv"])
        Tinv = X
        U = mm(Tinv * b[None, :], V, prec["uweo"])
        W = mm(Tinv * (b * gam)[None, :], K, prec["uweo"])
        E = U - mm(W, S.T, prec["uweo"])
        Aqk = np.tril(mm(Q, K.T, prec["kk"]) * gam[:, None] / gam[None, :])
        O[c0:c0 + C] = gam[:, None] * mm(Q, S.T, prec["uweo"]) + mm(Aqk, E, prec["uweo"])
        S = gam[-1] * S + mm((E * (gam[-1] / gam)[:, None]).T, K, prec["state"])
    return O, S


def errors(prec, T=256, seed=5):
    from gdn_prefill import reference
    rng = np.random.default_rng(seed)
    S0 = rng.standard_normal((D, D)) * 0.05
    k = rng.standard_normal((T, D)); k /= np.linalg.norm(k, axis=1, keepdims=True)
    v = rng.standard_normal((T, D))
    q = rng.standard_normal((T, D)) / np.sqrt(D)
    g = np.log(rng.uniform(0.85, 0.999, T))
    beta = rng.uniform(0.1, 0.9, T)
    O, S = chunked(S0, k, v, q, g, beta, prec)
    Or, Sr = reference(S0, k, v, q, g.astype(np.float32), beta.astype(np.float32))
    return float(np.max(np.abs(O - Or)) / np.max(np.abs(Or))), float(np.max(np.abs(S - Sr)) / np.max(np.abs(Sr)))


OPTIONS = {
    "FP32 (reference)": dict(kk="fp32", inv="fp32", uweo="fp32", state="fp32"),
    "A. BF16 in both arrays (0.3.1)": dict(kk="bf16", inv="bf16", uweo="bf16", state="bf16"),
    "B. BF16 only in MX1 (MX0 work in FP8)": dict(kk="fp8", inv="bf16", uweo="fp8", state="bf16"),
    "B'. BF16 only in MX1, U/W/E/O moved to MX1": dict(kk="fp8", inv="bf16", uweo="bf16", state="bf16"),
    "C. FP8 only, BF16 as FP8 hi/lo (3 passes)": dict(kk="fp8x3", inv="fp8x3", uweo="fp8x3", state="fp8x3"),
    "C'. as C, lo parts with the hi scale": dict(kk="fp8x3s", inv="fp8x3s", uweo="fp8x3s", state="fp8x3s"),
    "D. as C, inversion chain in plain FP8": dict(kk="fp8x3", inv="fp8", uweo="fp8x3", state="fp8x3"),
    "FP8 everywhere": dict(kk="fp8", inv="fp8", uweo="fp8", state="fp8"),
}

if __name__ == "__main__":
    for name, p in OPTIONS.items():
        eo, es = errors(p)
        print(f"{name:48s} O {eo * 100:7.3f} %   S {es * 100:7.3f} %")
