#!/usr/bin/env python3
"""CRYODYNE korak 1d: koliko se mogu sabiti eksponenti bez gubitaka (Q-016), u NASIM formatima.

Povod: LEXI (Kanani i dr., UW-Madison, arXiv 2603.15589) pokazuje da eksponenti BF16 u hibridnim
modelima nose ~3 bita informacije od 8, pa Huffman kod samo za eksponent smanjuje saobracaj ~1,4x.
LEXI meri samo BF16. Nas cip drzi KV u FP8 E4M3 (4-bitni eksponent), stanje u FP16 (5-bitni) i salje
aktivacije u BF16 (8-bitni). Ovde se meri, za svaki od tih slucajeva:
  - Shannon entropija polja eksponenta (donja granica)
  - stvarna prosecna duzina Huffman koda (jedna kodna knjiga po sloju, kao u LEXI)
  - bita po vrednosti posle kodiranja i odnos prema sirovom formatu.
Odluka (Q-016): kodiranje eksponenata u DMA ima smisla ako KV u FP8 padne za >= 10-12% (npr. 8 -> ~7 bita).

Pokretanje:
  python3 exponent_entropy.py --synthetic --out results                 # provera koda, bez modela (CPU)
  python3 exponent_entropy.py --model nvidia/Nemotron-H-8B-Base-8K --out results --tokens 4096
Rezultat: results/exponent_entropy.csv (+ ispis).
"""
import argparse, csv, heapq, math, os
from collections import Counter

import numpy as np

# (ime, bita eksponenta, bias, bita mantise + znak)  - IEEE-slicni formati
FORMATS = {"bf16": (8, 127, 8), "fp16": (5, 15, 11), "fp8_e4m3": (4, 7, 4)}


def exponent_field(x, fmt):
    """Polje eksponenta kakvo bi bilo posle pretvaranja u format fmt (nula/subnormalni -> 0)."""
    eb, bias, _ = FORMATS[fmt]
    x = np.asarray(x, dtype=np.float32).ravel()
    ax = np.abs(x)
    m, e = np.frexp(ax)                 # ax = m * 2**e, m u [0.5, 1)
    e = e.astype(np.int64) - 1 + bias   # IEEE eksponent sa biasom
    e[ax == 0] = 0
    e = np.clip(e, 0, (1 << eb) - 1)    # subnormalni -> 0, zasicenje na vrhu (E4M3 nema beskonacnost; grubo)
    return e


def entropy_bits(counts):
    n = sum(counts.values())
    return -sum(c / n * math.log2(c / n) for c in counts.values() if c)


def huffman_avg_bits(counts):
    """Prosecna duzina Huffman koda (bita po simbolu) za dati histogram."""
    if len(counts) == 1:
        return 1.0
    heap = [(c, i, {s: 0}) for i, (s, c) in enumerate(counts.items())]
    heapq.heapify(heap); k = len(heap)
    while len(heap) > 1:
        c1, _, d1 = heapq.heappop(heap); c2, _, d2 = heapq.heappop(heap)
        d = {s: l + 1 for s, l in {**d1, **d2}.items()}
        heapq.heappush(heap, (c1 + c2, k, d)); k += 1
    lens = heap[0][2]; n = sum(counts.values())
    return sum(counts[s] * lens[s] for s in counts) / n


def analyze(name, layer, tensor, fmt):
    eb, _, rest = FORMATS[fmt]
    e = exponent_field(tensor, fmt)
    c = Counter(e.tolist())
    H = entropy_bits(c); hb = huffman_avg_bits(c)
    raw = eb + rest
    coded = rest + hb
    return dict(tensor=name, layer=layer, format=fmt, values=e.size, distinct_exp=len(c), exp_bits=eb,
                entropy_bits=round(H, 3), huffman_bits=round(hb, 3), bits_per_value=round(coded, 3),
                raw_bits=raw, ratio=round(raw / coded, 3))


def synthetic():
    rng = np.random.default_rng(0)
    out = []
    for L in range(4):
        act = rng.standard_normal(2048 * 512) * (1 + 3 * (rng.random(2048 * 512) < 0.01))   # retki izuzeci
        kv = rng.standard_normal(256 * 4096) * 0.7
        st = rng.standard_normal(128 * 128 * 32) * 1e-2 * np.exp(rng.standard_normal(128 * 128 * 32))
        out += [analyze("aktivacije", L, act, "bf16"), analyze("KV", L, kv, "fp8_e4m3"), analyze("stanje", L, st, "fp16")]
    return out


def model_run(model_name, tokens):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(model_name, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(model_name, torch_dtype=torch.bfloat16, trust_remote_code=True).cuda().eval()
    try:
        from datasets import load_dataset
        text = "\n".join(load_dataset("wikitext", "wikitext-2-raw-v1", split="test")["text"])
    except Exception:  # bez mreze za skupove podataka: ponovljen tekst (slabije, ali radi)
        text = ("The quick brown fox jumps over the lazy dog. " * 2000)
    ids = tok(text, return_tensors="pt").input_ids[:, :tokens].cuda()
    acts = {}

    def hook(i):
        def f(_m, _inp, out):
            h = out[0] if isinstance(out, tuple) else out
            acts[i] = h.detach().float().cpu().numpy()
        return f
    layers = None
    for attr in ("model.layers", "backbone.layers", "model.model.layers"):
        obj = model
        try:
            for p in attr.split("."):
                obj = getattr(obj, p)
            layers = obj; break
        except AttributeError:
            continue
    hs = [l.register_forward_hook(hook(i)) for i, l in enumerate(layers)] if layers is not None else []
    with torch.no_grad():
        o = model(ids, use_cache=True)
    for h in hs:
        h.remove()
    rows = []
    for i, a in sorted(acts.items()):
        rows.append(analyze("aktivacije", i, a, "bf16"))
    cache = getattr(o, "past_key_values", None)
    if cache is not None:
        for attr in dir(cache):
            if attr.startswith("_"):
                continue
            val = getattr(cache, attr, None)
            if not isinstance(val, (list, tuple)) or not val or not hasattr(val[0], "shape"):
                continue
            kind = "KV" if ("key" in attr or "value" in attr) else ("stanje" if "ssm" in attr else None)
            if kind is None:
                continue
            for i, t in enumerate(val):
                if t is None or t.numel() == 0:
                    continue
                arr = t.detach().float().cpu().numpy()
                rows.append(analyze(f"{kind}:{attr}", i, arr, "fp8_e4m3" if kind == "KV" else "fp16"))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model"); ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--tokens", type=int, default=4096); ap.add_argument("--out", default="results")
    a = ap.parse_args()
    rows = synthetic() if a.synthetic or not a.model else model_run(a.model, a.tokens)
    os.makedirs(a.out, exist_ok=True)
    tag = "synthetic" if (a.synthetic or not a.model) else a.model.split("/")[-1]
    path = os.path.join(a.out, f"exponent_entropy_{tag}.csv")
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    # sazetak po vrsti
    groups = {}
    for r in rows:
        groups.setdefault((r["tensor"].split(":")[0], r["format"]), []).append(r)
    print(f"Kodiranje eksponenata ({tag}), prosek po slojevima:")
    for (k, fmt), rs in groups.items():
        vals = sum(r["values"] for r in rs)
        bpv = sum(r["bits_per_value"] * r["values"] for r in rs) / vals
        H = sum(r["entropy_bits"] * r["values"] for r in rs) / vals
        raw = rs[0]["raw_bits"]
        print(f"  {k:10} {fmt:9} entropija eksp. {H:4.2f} bita  ->  {bpv:5.2f} od {raw} bita po vrednosti  ({raw / bpv:4.2f}x)")
    print(f"zapisano: {path}")


if __name__ == "__main__":
    main()
