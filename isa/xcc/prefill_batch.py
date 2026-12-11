"""0.3.3 (task 16): Qwen3-Next prefill with the prefills of B agents in one pass over the weights.

A 512-token prefill of one agent spends ~90 % of its time in MoE: each of the 512 experts sees ~10 tokens,
so the expert weights are read from LPDDR5X for little work. With B agents in one pass (the fuse option
of step2/swarm_sim.py) every expert sees ~10 B tokens for the same weight traffic. Here the MoE part is
measured in xcrysim for each B (GEMMs of 10 B rows per expert, weights from LPDDR5X); the other parts
scale with B (they are per-token work). One chip, 24 tiles.
python3 prefill_batch.py      # writes ../pdf/prefill_batch_v033.json
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import qwen3next_layer as Q  # noqa: E402


def moe_layer(tok, tiles=24):
    import gemm
    m = max(1, round(tok * Q.TOPK / Q.EXP))
    gu = gemm.run_gemm(max(16, m), Q.HID, 2 * Q.EI, 1)["cycles"]
    dn = gemm.run_gemm(max(16, m), Q.EI, Q.HID, 1)["cycles"]
    return (gu + dn) * math.ceil(Q.EXP / tiles), m


def run(T=512, Bs=(1, 2, 4, 8, 16, 24), rows=None):
    rows = rows or Q.measure(T, quick=True)
    gdn = sum(r["cycles"] for r in rows if r["layer"] == "GDN")
    att = sum(r["cycles"] for r in rows if r["layer"] == "ATT")
    other_moe = sum(r["cycles"] for r in rows if r["layer"] == "MoE" and not r["part"].startswith("512"))
    out = []
    for B in Bs:
        moe, m = moe_layer(B * T)
        model = B * (36 * gdn + 12 * att) + 48 * (moe + B * other_moe)
        out.append(dict(B=B, tok_per_expert=m, moe_layer_cycles=moe, model_cycles=model,
                        ms_per_agent=model / B / 0.9e6, ms_pass=model / 0.9e6, tok_per_s=B * T / (model / 0.9e9),
                        moe_share=48 * moe / model))
        print(out[-1], flush=True)
    return out


if __name__ == "__main__":
    r = run()
    json.dump(r, open(os.path.join(HERE, "..", "pdf", "prefill_batch_v033.json"), "w"), indent=1)
