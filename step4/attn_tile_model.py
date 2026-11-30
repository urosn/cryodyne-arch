#!/usr/bin/env python3
"""CRYODYNE korak 4a: efikasnost atencije (FlashAttention tok podataka) na polju K1 sa sistolickim nizom.

Meri se pretpostavka Q-012: koliki deo vrsnog racunanja polja (64x64 MAC, FP8) atencija stvarno koristi
pri obradi ulaza (prefill) i pri dekodiranju, za Qwen3-Next slojeve sa atencijom (glava 256, GQA 16:2).

Tri dela:
  1. ws_array_sim  - simulacija niza PE-ova po taktu (weight-stationary, mali niz), racuna stvarni
                     rezultat i broji taktove. Sluzi da potvrdi formulu za taktove iz dela 2.
  2. ws_gemm_cycles - formula za taktove GEMM-a na nizu R x C (punjenje, praznjenje, zamena tezina
                     sa ili bez dvostrukog baferovanja stacionarnih vrednosti).
  3. attention_tile - FlashAttention-2 na jednom polju: blok upita (8 glava iz iste GQA grupe x Br tokena),
                     petlja po KV blokovima od Bc tokena; S = Q K^T, online softmax na vektorskoj jedinici,
                     O += P V; dovod K/V kroz mrezu na cipu (NoC) iz DRAM-a; preklapanje faza (ping-pong) ili ne.
Ispis: efikasnost = korisni MAC / (vrsni MAC x taktovi), za vise varijanti. Rezultat: results/attn_eff.csv.
Pretpostavke (svaka je oznacena u kodu) su za 16 nm K1-16; menjaju se argumentima. Pokretanje: python3 attn_tile_model.py
"""
import csv, itertools, math, os
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))


# ------------------------------------------------------------------ 1. simulacija niza po taktu
def ws_array_sim(A, B, R, C):
    """Weight-stationary niz R x C: B (K x N, K<=R, N<=C) je stacionaran u PE[k][n];
    redovi A (M x K) ulaze sa leve strane, red k zakasnjen k taktova (skew); parcijalne sume teku nadole.
    Vraca (rezultat M x N, broj taktova od prvog ulaza do poslednjeg izlaza)."""
    M, K = A.shape; K2, N = B.shape
    assert K == K2 and K <= R and N <= C
    a_reg = np.zeros((R, C)); a_val = np.zeros((R, C), bool)
    p_reg = np.zeros((R, C)); p_val = np.zeros((R, C), bool); p_row = -np.ones((R, C), int)
    out = np.zeros((M, N)); done = 0; cyc = 0
    W = np.zeros((R, C)); W[:K, :N] = B
    while done < M * N:
        # izlaz sa dna niza (red K-1 je poslednji koji ima tezine)
        for n in range(N):
            if p_val[K - 1, n]:
                out[p_row[K - 1, n], n] = p_reg[K - 1, n]; done += 1
        na = np.zeros((R, C)); nav = np.zeros((R, C), bool)
        npp = np.zeros((R, C)); npv = np.zeros((R, C), bool); npr = -np.ones((R, C), int)
        for k in range(K):
            for n in range(N):
                # ulaz a: sa leve ivice (kolona 0) ili od suseda levo
                if n == 0:
                    m = cyc - k
                    av, aval = (A[m, k], True) if 0 <= m < M else (0.0, False)
                    arow = m
                else:
                    av, aval = a_reg[k, n - 1], a_val[k, n - 1]
                    arow = None
                if not aval:
                    continue
                # parcijalna suma odozgo
                if k == 0:
                    ps = 0.0; row = (cyc - n) if n else arow
                else:
                    if not p_val[k - 1, n]:
                        continue
                    ps = p_reg[k - 1, n]; row = p_row[k - 1, n]
                na[k, n] = av; nav[k, n] = True
                npp[k, n] = ps + av * W[k, n]; npv[k, n] = True; npr[k, n] = row
        a_reg, a_val, p_reg, p_val, p_row = na, nav, npp, npv, npr
        cyc += 1
    return out, cyc


def ws_tile_cycles(M, K, N):
    """Formula za jednu stacionarnu ploccicu (K<=R, N<=C): M redova + skew K + prolaz N - 1."""
    return M + K + N - 1


# ------------------------------------------------------------------ 2. formula za GEMM na nizu
def ws_gemm_cycles(M, K, N, R=64, C=64, double_buffer=True, load_bw=None):
    """Taktovi za (M x K) @ (K x N) na nizu R x C sa ponovnom upotrebom stacionarnih plocica.
    double_buffer: sledeca stacionarna plocica se ucitava dok tekuca radi (senka registara);
    bez toga svaka zamena kosta ucitavanje (R redova = R taktova, pretpostavka: jedan red po taktu).
    Vraca (taktovi, korisni MAC)."""
    nk, nn = math.ceil(K / R), math.ceil(N / C)
    tiles = nk * nn
    load = R if load_bw is None else math.ceil(R * C / load_bw)
    if double_buffer:
        per = max(M, load)                       # zamena skrivena ako M >= vreme ucitavanja
        cyc = tiles * per + R + C - 1 + load     # prvo ucitavanje + punjenje/praznjenje jednom
    else:
        cyc = tiles * (load + M + R + C - 1)
    return cyc, M * K * N


# ------------------------------------------------------------------ 3. FlashAttention na polju
def attention_tile(T_q, ctx, Br=64, Bc=256, d=256, gqa=8, R=64, C=64, clk_ghz=1.25,
                   vec_ops_cyc=512, sm_ops=8, tile_bw_Bcyc=32.0, kv_bytes=1, overlap=True,
                   double_buffer=True, causal_new=True, kv_reuse_tiles=1):
    """Jedno polje obradjuje T_q novih tokena za jednu KV glavu (gqa glava upita u istoj grupi)
    nad kontekstom ctx (+ uzrocni deo novih tokena). Vraca recnik sa taktovima i efikasnoscu.
    vec_ops_cyc: operacija vektorske jedinice po taktu (pretpostavka: 512 trake);
    sm_ops: operacija po elementu S (max, oduzimanje, exp ~4, zbir, pretvaranje u FP8);
    tile_bw_Bcyc: dovod K/V u polje, bajta po taktu (deo DRAM propusnosti + mreza);
    kv_reuse_tiles: koliko polja deli isti dovedeni K/V blok (multicast kroz NoC), 1 = bez deljenja."""
    M = gqa * Br                                  # redovi upita: 8 glava x Br tokena (pakovanje GQA grupe)
    n_qb = math.ceil(T_q / Br)
    tot_cyc = 0; useful = 0
    for qb in range(n_qb):
        kv_len = ctx + (min((qb + 1) * Br, T_q) if causal_new else T_q)
        n_kb = math.ceil(kv_len / Bc)
        c_s, u_s = ws_gemm_cycles(M, d, Bc, R, C, double_buffer)      # S = Q K^T (K^T stacionaran)
        c_o, u_o = ws_gemm_cycles(M, Bc, d, R, C, double_buffer)      # O += P V (V stacionaran)
        c_vec = math.ceil(M * Bc * sm_ops / vec_ops_cyc) + math.ceil(M * d * 2 / vec_ops_cyc)  # softmax + skaliranje O
        c_dma = math.ceil(2 * Bc * d * kv_bytes / tile_bw_Bcyc / kv_reuse_tiles)
        if overlap:   # ping-pong: GEMM jednog bloka uz softmax drugog i dovod treceg
            per_block = max(c_s + c_o, c_vec, c_dma)
            cyc = n_kb * per_block + c_s + c_vec          # punjenje cevovoda
        else:
            cyc = n_kb * (c_s + c_vec + c_o + c_dma)
        # korisno: samo stvarni parovi (upit, kljuc), uz uzrocnu masku na novim tokenima
        q_lo, q_hi = qb * Br, min((qb + 1) * Br, T_q)
        pairs = sum(ctx + (t + 1 if causal_new else T_q) for t in range(q_lo, q_hi)) * gqa
        useful += pairs * d * 2                           # MAC: QK^T i PV
        tot_cyc += cyc
    peak = R * C * tot_cyc
    return dict(T_q=T_q, ctx=ctx, Br=Br, Bc=Bc, M=M, overlap=overlap, double_buffer=double_buffer,
                tile_bw_Bcyc=tile_bw_Bcyc, kv_reuse_tiles=kv_reuse_tiles, vec_ops_cyc=vec_ops_cyc,
                cycles=tot_cyc, ms_at_clk=tot_cyc / clk_ghz / 1e6, eff=useful / peak)


def decode_tile(ctx, q_tok=1, d=256, gqa=8, R=64, C=64, tile_bw_Bcyc=32.0, kv_bytes=1, Bc=256):
    """Dekodiranje: q_tok tokena (1, ili 4 sa MTP) x 8 glava = M redova; K/V se citaju jednom.
    Vraca efikasnost racunanja i odnos racunanja i dovoda (da li je ograniceno memorijom)."""
    M = gqa * q_tok
    n_kb = math.ceil(ctx / Bc)
    c_s, _ = ws_gemm_cycles(M, d, Bc, R, C, True); c_o, _ = ws_gemm_cycles(M, Bc, d, R, C, True)
    c_dma = math.ceil(2 * Bc * d * kv_bytes / tile_bw_Bcyc)
    cyc = n_kb * max(c_s + c_o, c_dma)
    useful = M * ctx * d * 2
    return dict(ctx=ctx, q_tok=q_tok, M=M, eff=useful / (R * C * cyc), bound="memorija" if c_dma > c_s + c_o else "racunanje")


def main():
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    # 1. provera formule simulacijom po taktu (mali niz 8 x 8, slucajne matrice)
    rng = np.random.default_rng(0); ok = True
    print("1. Provera formule za taktove simulacijom niza po taktu (8 x 8 PE):")
    for M, K, N in [(5, 8, 8), (16, 8, 8), (12, 5, 7), (1, 8, 8)]:
        A = rng.standard_normal((M, K)); B = rng.standard_normal((K, N))
        out, cyc = ws_array_sim(A, B, 8, 8)
        f = ws_tile_cycles(M, K, N); good = np.allclose(out, A @ B) and cyc == f
        ok &= good
        print(f"   M={M:2} K={K} N={N}: simulacija {cyc:3} taktova, formula {f:3}, rezultat tacan: {np.allclose(out, A @ B)}")
    print("   formula potvrdjena" if ok else "   FORMULA SE NE SLAZE")

    # 2. prefill: 2048 novih tokena nad 64k konteksta (scenario iz swarm_sim), i nad 8k
    rows = []
    print("\n2. Obrada ulaza (prefill), 2048 novih tokena, jedna KV glava na jednom polju:")
    base = dict(T_q=2048)
    variants = [
        ("osnova: preklapanje, dvostruki bafer, dovod 32 B/takt", {}),
        ("bez preklapanja faza", dict(overlap=False)),
        ("bez dvostrukog bafera stacionarnih", dict(double_buffer=False)),
        ("bez oba", dict(overlap=False, double_buffer=False)),
        ("Br=32 (manji blok upita)", dict(Br=32)),
        ("Bc=128", dict(Bc=128)),
        ("dovod 16 B/takt", dict(tile_bw_Bcyc=16.0)),
        ("dovod 8 B/takt", dict(tile_bw_Bcyc=8.0)),
        ("dovod 8 B/takt + deljenje K/V na 4 polja (multicast)", dict(tile_bw_Bcyc=8.0, kv_reuse_tiles=4)),
        ("vektorska jedinica 128 op/takt", dict(vec_ops_cyc=128)),
        ("vektorska jedinica 64 op/takt", dict(vec_ops_cyc=64)),
        ("vektorska jedinica 64 op/takt, exp 16 op", dict(vec_ops_cyc=64, sm_ops=20)),
    ]
    for ctx in (65536, 8192):
        for name, ch in variants:
            r = attention_tile(ctx=ctx, **dict(base, **ch)); r["variant"] = name; r["phase"] = "prefill"
            rows.append(r)
            print(f"   ctx {ctx:6}  {name:52} efikasnost {r['eff']:.3f}")
    # 3. dekodiranje
    print("\n3. Dekodiranje (atencija nad KV), jedna KV glava:")
    for q in (1, 4):
        for ctx in (8192, 65536):
            r = decode_tile(ctx, q_tok=q)
            print(f"   q={q} ctx {ctx:6}: efikasnost racunanja {r['eff']:.3f}, ograniceno: {r['bound']}")
            rows.append(dict(variant=f"dekodiranje q={q}", phase="decode", ctx=ctx, eff=r["eff"], M=r["M"]))
    keys = sorted({k for r in rows for k in r})
    with open(os.path.join(HERE, "results", "attn_eff.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(rows)
    print("\nzapisano: results/attn_eff.csv")


if __name__ == "__main__":
    main()
