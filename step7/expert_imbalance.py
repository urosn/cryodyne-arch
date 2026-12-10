#!/usr/bin/env python3
"""Q-023 / ISA v0.3 item 24: how much a Duo/Quad loses to expert-load imbalance between chips.

Qwen3-Next-80B-A3B: 512 experts per layer, top-10, 48 layers. Experts are split across C chips.
Per decode step every chip waits for the slowest one, so per layer the efficiency is mean/max of
(a) unique experts touched per chip (weight bytes read: the decode is memory-bound) and
(b) tokens routed per chip (compute). Router popularity is lognormal with spread sigma (0 = uniform);
a trained router with a balance loss sits near sigma 0.3-0.6 (assumption, not measured here).
Placement: 'naive' = experts 0..E/C-1 on chip 0 etc.; 'balanced' = greedy by profiled popularity,
profiled on a separate sample (so the profile is imperfect).
Output: results/expert_imbalance.csv. Run: python3 expert_imbalance.py
"""
import csv, os
import numpy as np

E, K, LAYERS = 512, 10, 48
HERE = os.path.dirname(os.path.abspath(__file__))


def place(pop, C, kind):
    if kind == "naive":
        return np.arange(E) * C // E
    order = np.argsort(-pop); load = np.zeros(C); out = np.zeros(E, int)
    for e in order:
        c = int(np.argmin(load)); out[e] = c; load[c] += pop[e]
    return out


def run(C, tokens, sigma, kind, rng, trials=40):
    eff_b, eff_t = [], []
    for _ in range(trials):
        pop_true = np.exp(sigma * rng.standard_normal((LAYERS, E)))
        pop_prof = pop_true * np.exp(0.3 * sigma * rng.standard_normal((LAYERS, E)))   # imperfect profile
        for L in range(LAYERS):
            p = pop_true[L] / pop_true[L].sum()
            chip = place(pop_prof[L], C, kind)
            # top-K without replacement, Gumbel trick
            g = np.log(p)[None, :] + rng.gumbel(size=(tokens, E))
            pick = np.argpartition(-g, K, axis=1)[:, :K]
            used = np.zeros(E, bool); used[pick.ravel()] = True
            uniq = np.bincount(chip[used], minlength=C)
            tok = np.bincount(chip[pick.ravel()], minlength=C)
            eff_b.append(uniq.mean() / uniq.max()); eff_t.append(tok.mean() / tok.max())
    return float(np.mean(eff_b)), float(np.mean(eff_t))


def main():
    rng = np.random.default_rng(23)
    rows = []
    print(f"{'chips':>5} {'tokens/step':>11} {'sigma':>5} {'placement':>9}  bytes-eff  token-eff")
    for C in (2, 4):
        for tokens in (4, 128, 512):          # 1 agent x 4 MTP tokens, 32 agents, 128 agents
            for sigma in (0.0, 0.5, 1.0):
                for kind in ("naive", "balanced"):
                    b, t = run(C, tokens, sigma, kind, rng, trials=6)
                    rows.append(dict(chips=C, tokens_per_step=tokens, sigma=sigma, placement=kind,
                                     eff_weight_bytes=round(b, 3), eff_tokens=round(t, 3)))
                    print(f"{C:5d} {tokens:11d} {sigma:5.1f} {kind:>9}  {b:9.3f}  {t:9.3f}")
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "expert_imbalance.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


if __name__ == "__main__":
    main()
