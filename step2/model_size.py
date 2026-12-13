#!/usr/bin/env python3
"""CRYODYNE: do koje velicine modela vazi Quad-256, i sta je za koji model najbolja kartica. (13. dec 2026)

Nastavak capacity.py i prefix_share.py. Ista mehanika roja (swarm_sim, kriterijum p95 celog kruga < 10 s, MXFP4
tezine, KV u FP8, MTP 3/2,5, deljeni prefiks), ali cetiri modela razlicite velicine (step0/workloads.yaml):
  qwen3_next_80b_a3b   80B / 3B aktivno,  hibrid GDN + atencija,  ~43 GB u MXFP4  (dosadasnja osnova)
  qwen3_235b_a22b     235B / 21B,         ciste GQA atencije,     ~125 GB
  qwen35_397b_a17b    397B / 15B,         hibrid GDN + atencija,  ~212 GB
  deepseek_v3_671b    671B / 36B,         MLA,                    ~357 GB
Uredjaji: K1 D-64 Quad sa 64 / 128 / 256 GB po cipu (256 / 512 / 1024 GB; 1024 GB trazi pakete od 16 GB na x64
— PROVERITI), GPU 2029 kao N kartica od 96 GB po 9.000 USD (najmanji N u koji model staje i 2N; N kartica se
modeluje kao jedan uredjaj sa vezom 0,9 — optimisticno za GPU), Asimov-like 288 i 864 GB (cena iz perf_per_cost).
Deljenje: dve varijante — ceo pocetni kontekst (kao do sada) i izmereno (prvih 3072 tokena, prefix_share.py).
Model koji ne staje (tezine > 0,9 x memorija) se ne simulira ("ne staje").
Izlaz: results/model_size.csv. Pokretanje: python3 model_size.py (~30-60 min prvi put; kes node14_agents.json)
"""
import csv, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import node14_levers as nl       # noqa: E402
import revc_sensitivity as r     # noqa: E402
import swarm_sim as s            # noqa: E402
import perf_per_cost as pc       # noqa: E402
import capacity as cap           # noqa: E402

MODELS = ["qwen3_next_80b_a3b", "qwen3_235b_a22b", "qwen35_397b_a17b", "deepseek_v3_671b"]
SHARES = {"ceo prefiks": [], "3072 tokena": [["share_tok", 3072]]}
GPU_GB, GPU_USD = 96, 9000.0


def weights_gb(m):
    m0 = s.MODEL; s.set_model(m)
    w = s.WEIGHTS_GB; s.set_model(m0)
    return w


def plan():
    sim_gbs = round(pc.ASIMOV["realized_gbs"] / 0.8, 1)
    out = []
    for m in MODELS:
        w = weights_gb(m)
        mopt = [] if m == "qwen3_next_80b_a3b" else [["model", m]]   # osnova bez opcije -> isti kes kao ranije
        for sh, sopt in SHARES.items():
            opt = mopt + sopt
            for gb in (64, 128, 256):
                bom, price = cap.quad_price(gb)
                out.append((m, w, sh, f"K1 Quad {gb * 4} GB", gb * 4, price, ["k1", [1.15, 64, 4, 1092.2, gb, list(opt)]]))
            n = 1
            while 0.9 * GPU_GB * n < w * 1.05:
                n *= 2
            for k in (n, 2 * n):
                gopt = opt + ([["n_gpu", k]] if k > 1 else [])
                out.append((m, w, sh, f"GPU x{k} ({k * GPU_GB} GB)", k * GPU_GB, k * GPU_USD, ["gpu", [sorted(gopt), 1.0]]))
            for gb in (288, 864):
                out.append((m, w, sh, f"Asimov-like {gb} GB", gb, pc.asimov_cost(gb)[1],
                            ["k1", [pc.ASIMOV["f"], pc.ASIMOV["arrays"], 1, sim_gbs, gb, list(opt)]]))
    return out


def main():
    p = plan()
    fits = [x for x in p if 0.9 * x[4] > x[1] * 1.02]
    cache = nl.solve([x[6] for x in fits])
    rows = []
    for m, w, sh, dev, mem, price, job in p:
        ok = 0.9 * mem > w * 1.02
        a = cache[nl.jkey(job)] if ok else {k: 0 for k in r.SCEN}
        rows.append(dict(model=m, weights_gb=round(w), sharing=sh, device=dev, memory_gb=mem, price_usd=round(price),
                         fits=ok, **{f"agents_{k}": a[k] for k in r.SCEN},
                         **{f"per_k_usd_{k}": round(a[k] / price * 1000, 1) for k in r.SCEN}))
    for x in rows:
        tag = "" if x["fits"] else "  (ne staje)"
        print(f"{x['model']:20} {x['sharing']:12} {x['device']:22} {x['price_usd']:>7} | "
              f"{x['agents_8k']:>4}/{x['agents_64k']:>4}/{x['agents_alati 512']:>5} | "
              f"{x['per_k_usd_8k']:>5}/{x['per_k_usd_64k']:>5}/{x['per_k_usd_alati 512']:>6}{tag}")
    out = os.path.join(HERE, "results", "model_size.csv")
    with open(out, "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0])); wr.writeheader(); wr.writerows(rows)
    print("zapisano:", out)


if __name__ == "__main__":
    main()
