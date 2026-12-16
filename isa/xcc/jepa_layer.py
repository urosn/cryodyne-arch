"""Q-030: jedan sloj prediktora V-JEPA 2-AC (sirina 1024, 16 glava od 64, MLP 4096, GELU) na cipu D-48 u xcrysim-u.

Raspored: paralelno po podacima. Planiranje CEM-om daje N x 258 tokena istog modela, pa svako polje racuna svoje
redove (svoje uzorke) sa celim tezinama; tezine svako polje cita iz LPDDR5X (bez NOC.MCAST).
Svaki red tabele kaze da li je simulirano (xcrysim, rezultat proveren prema NumPy-ju) ili procenjeno.

  - linearni slojevi (QKV, izlaz atencije, MLP gore sa GELU, MLP dole) u FP8:  xcc/gemm.py, jedno polje, 256 redova;
    da 24 polja istovremeno ne zagusuju mrezu i DRAM, provereno je za 1024 -> 1024 sa noc_model = mesh;
  - dvosmerna atencija, 16 glava od 64, kadar od 258 tokena poravnat na 320 (kljucevi 258-319 iskljuceni
    pomerajem kolona u epilogu): xcc/attn_prefill.py (causal=False), BF16;
  - rezidualno sabiranje + LayerNorm (gama i beta uklopljeni u sledeci linearni sloj): VPU kernel ispod;
  - ulazna (1408 -> 1024) i izlazna (1024 -> 1408) projekcija prediktora: jednom po koraku, ne po sloju.
Pokretanje: python3 isa/xcc/jepa_layer.py   ->   isa/results/jepa_layer.json
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

WID, HEADS, HD, MLP, DEPTH, ENC = 1024, 16, 64, 4096, 24, 1408
TPF, TPAD = 258, 320
CLK = 0.9e9
TILES = 24
PEAK_TILE = 2 * 2 * 64 * 64           # FLOP po taktu po polju u FP8 (dva niza)


def gen_add_ln(R, W=WID, eps=1e-6):
    """h = x + y (BF16, upisuje se nazad u x), n = (h - mean) / sqrt(var + eps) u FP8.
    td0 = x (R x W, BF16), td1 = y (R x W, BF16), td2 = n (R x W, FP8). 16 vektora po redu od 1024."""
    nv = W // 64
    L = ["li t0, 64", "VSETVL t1, t0", f"fli f10, {1.0 / W}", f"fli f11, {eps}", "fli f12, 1.0",
         "li s0, 0", f"li s1, {R * W}", f"li s2, {W}", "row:"]
    for c in range(nv):
        L += [f"addi t1, s0, {c * 64}", f"VLD v{c}, td0, t1", f"VLD v16, td1, t1", f"VADD v{c}, v{c}, v16",
              f"VST v{c}, td0, t1"]
    L += ["VADD v16, v0, v1"] + [f"VADD v16, v16, v{c}" for c in range(2, nv)]
    L += ["VREDSUM f1, v16", "fmul.s f1, f1, f10"]
    L += [f"VSUB.F v{c}, v{c}, f1" for c in range(nv)]
    L += ["VMUL v16, v0, v0"] + [f"VFMA v16, v{c}, v{c}" for c in range(1, nv)]
    L += ["VREDSUM f2, v16", "fmul.s f2, f2, f10", "fadd.s f2, f2, f11", "fsqrt.s f2, f2", "fdiv.s f2, f12, f2"]
    for c in range(nv):
        L += [f"VMUL.F v{c}, v{c}, f2", f"addi t1, s0, {c * 64}", f"VST v{c}, td2, t1"]
    L += ["add s0, s0, s2", "blt s0, s1, row", "wfi"]
    return "\n".join(L)


def run_add_ln(R=64, seed=5):
    import xcrysim as X
    from xcrysim import fp
    from xcrysim.machine import Desc
    rng = np.random.default_rng(seed)
    x = fp.round_to(rng.standard_normal((R, WID)), fp.BF16)
    y = fp.round_to(rng.standard_normal((R, WID)) * 0.5, fp.BF16)
    ch = X.Chip([X.assemble(gen_add_ln(R))])
    ch.mem.put(0x0, fp.to_bytes(x.reshape(-1), fp.BF16))
    ch.mem.put(0x40000, fp.to_bytes(y.reshape(-1), fp.BF16))
    t = ch.tiles[0]
    t.td[0] = Desc(0x0, R, WID, WID * 2, fp.BF16)
    t.td[1] = Desc(0x40000, R, WID, WID * 2, fp.BF16)
    t.td[2] = Desc(0x80000, R, WID, WID, fp.FP8E4M3)
    cyc = ch.run()
    h = fp.from_bytes(ch.mem.get(0x0, R * WID * 2), fp.BF16, R * WID).reshape(R, WID)
    n = fp.from_bytes(ch.mem.get(0x80000, R * WID), fp.FP8E4M3, R * WID).reshape(R, WID)
    h_ref = fp.round_to((x.astype(np.float32) + y.astype(np.float32)), fp.BF16)
    hr = (x.astype(np.float64) + y.astype(np.float64))
    n_ref = (hr - hr.mean(1, keepdims=True)) / np.sqrt(hr.var(1, keepdims=True) + 1e-6)
    err_h = float(np.max(np.abs(h - h_ref)))
    err_n = float(np.max(np.abs(n - n_ref)) / np.max(np.abs(n_ref)))
    return dict(cycles=cyc, per_row=cyc / R, err_h=err_h, err_n=err_n)


def run_dp_gemm(M, K, N, tiles, timing=None, act=0):
    """Paralelno po podacima: svako polje svojih M redova, cele tezine iz istog LPDDR5X opsega."""
    import gemm
    import xcrysim as X
    from xcrysim import fp
    rng = np.random.default_rng(0)
    W = fp.round_to(rng.standard_normal((K, N)) * 0.1, fp.FP8E4M3)
    ch = X.Chip([X.assemble(gemm.gen_gemm(M, K, N, 1, act))] * tiles,
                dram_bytes=max(32 << 20, K * N + (1 << 20)), timing=timing)
    ch.mem.put(X.DRAM_BASE, fp.to_bytes(W.reshape(-1), fp.FP8E4M3))
    bufs = (M * K + 0xFFF) & ~0xFFF
    cbase = bufs + 4 * 0x1000
    As = []
    for t in range(tiles):
        A = fp.round_to(rng.standard_normal((M, K)), fp.FP8E4M3)
        As.append(A)
        ch.mem.put(0, fp.to_bytes(A.reshape(-1), fp.FP8E4M3), tile=t)
        x = ch.tiles[t].x
        x[10], x[11], x[12] = 0, 0, cbase
        x[13], x[14], x[15], x[16] = bufs, bufs + 0x1000, bufs + 0x2000, bufs + 0x3000
        x[17] = 1 << t
    cyc = ch.run()
    err = 0.0
    for t in range(tiles):
        C = fp.from_bytes(ch.mem.get(cbase, M * N * 2, tile=t), fp.BF16, M * N).reshape(M, N)
        ref = fp.round_to(fp.ACT[act]((As[t].astype(np.float64) @ W).astype(np.float32)), fp.BF16)
        err = max(err, float(np.max(np.abs(C - ref)) / np.max(np.abs(ref))))
    dram = sum(tl.stats["dma_bytes"] for tl in ch.tiles)
    return dict(cycles=cyc, err=err, dram_bytes_per_cycle=dram / cyc)


def measure():
    import gemm
    import attn_prefill
    rows = []

    def add(part, cyc_per_sample, flop_per_sample, how):
        rows.append(dict(part=part, cycles=float(cyc_per_sample), flop=float(flop_per_sample), how=how))

    s = TPF / 256.0                                     # redova uzorka po bloku od 256
    for nm, K, N, act in (("QKV 1024 -> 3072", WID, 3 * WID, 0), ("izlaz atencije 1024 -> 1024", WID, WID, 0),
                          ("MLP gore 1024 -> 4096, GELU", WID, MLP, 2), ("MLP dole 4096 -> 1024", MLP, WID, 0)):
        r = gemm.run_gemm(256, K, N, 1, act=act)
        add(nm, r["cycles"] * s, 2 * TPF * K * N, "simulirano, 1 polje x 256 redova, FP8, greska %.1e" % r["err"])
    a = attn_prefill.run_attn(TPAD, HD, causal=False, valid=TPF)
    add("atencija, 16 glava od 64 (258 -> 320)", a["cycles"] * HEADS, 4 * TPF * TPF * WID,
        "simulirano po glavi, dvosmerno, BF16, greska %.1e" % a["err"])
    ln = run_add_ln(64)
    add("2 x (rezidualno + LayerNorm)", 2 * ln["per_row"] * TPF, 0,
        "simulirano, VPU, %.0f taktova po redu, greska %.1e" % (ln["per_row"], ln["err_n"]))
    layer = sum(r["cycles"] for r in rows)
    flop = sum(r["flop"] for r in rows)
    io_in = gemm.run_gemm(256, ENC, WID, 1, act=0)["cycles"] * s
    io_out = gemm.run_gemm(256, WID, 1536, 1, act=0)["cycles"] * s * ENC / 1536
    io = dict(cycles=io_in + io_out, flop=2 * TPF * 2 * ENC * WID,
              how="simulirano (izlaz 1024 -> 1536, srazmerno na 1408)")
    dp = run_dp_gemm(256, WID, WID, TILES, timing=dict(noc_model="mesh"))
    one = gemm.run_gemm(256, WID, WID, 1, act=0)
    step_cyc = DEPTH * layer + io["cycles"]
    step_flop = DEPTH * flop + io["flop"]
    eff = step_flop / (step_cyc * PEAK_TILE)
    w1 = 800 * 10 * step_cyc / TILES / CLK             # W1: 8000 uzorak-koraka, 24 polja paralelno
    return dict(rows=rows, layer_cycles=layer, io=io, step_cycles=step_cyc, step_flop=step_flop,
                efficiency_fp8=eff, w1_s_per_action_one_chip=w1,
                dp24_mesh=dict(cycles=dp["cycles"], one_tile_cycles=one["cycles"],
                               slowdown=dp["cycles"] / one["cycles"], err=dp["err"],
                               dram_bytes_per_cycle=dp["dram_bytes_per_cycle"]))


def main():
    res = measure()
    out = os.path.join(os.path.dirname(HERE), "results", "jepa_layer.json")
    json.dump(res, open(out, "w"), indent=1)
    print(f"{'deo sloja':42} {'taktova/uzorak':>14} {'efik. FP8':>9}  kako")
    for r in res["rows"]:
        e = r["flop"] / (r["cycles"] * PEAK_TILE) if r["flop"] else 0
        print(f"{r['part']:42} {r['cycles']:14.0f} {e:9.2f}  {r['how']}")
    print(f"sloj ukupno: {res['layer_cycles']:.0f} taktova po uzorku; korak prediktora (24 sloja + ulaz/izlaz): "
          f"{res['step_cycles']:.0f}")
    print(f"efikasnost koraka prema vrsnom FP8: {res['efficiency_fp8']:.3f}")
    d = res["dp24_mesh"]
    print(f"24 polja istovremeno (mesh): {d['cycles']} prema {d['one_tile_cycles']} za jedno polje "
          f"(x{d['slowdown']:.3f}), DRAM {d['dram_bytes_per_cycle']:.0f} B/takt od 1213")
    print(f"W1 (800 x 10 uzorak-koraka) na jednom D-48: {res['w1_s_per_action_one_chip']:.2f} s po akciji")


if __name__ == "__main__":
    main()
