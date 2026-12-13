#!/usr/bin/env python3
"""CRYODYNE: koliko konteksta agenti stvarno dele — merenje na javnim produkcionim tragovima. (13. dec 2026)

Pitanje iz FAZE_I_POLUGE.md: dobitak Quad-256 stoji na pretpostavci da agenti dele dugacak zajednicki pocetak
konteksta (share=True u swarm_sim). Ovde se to meri na tragovima Mooncake (Kimi, Moonshot AI; FAST'25,
github.com/kvcache-ai/Mooncake, FAST25-release/traces): jedan sat stvarnog saobracaja, za svaki zahtev duzina
ulaza i lista hes-ova blokova od 512 tokena. Isti hes = isti prefiks do tog bloka (KV moze da se deli).
Tekst nije objavljen, pa se ne zna STA je zajednicko (sistemska uputstva, alati, raniji krugovi istog razgovora).

Mere:
  A. Udeo blokova koji su vec vidjeni u ranijem zahtevu (koliko bi prefiksni kes pogodio; gornja granica,
     beskonacan kes). Deli se na "javne" blokove (koje koristi >= POP razlicitih zahteva — tipicno sistemska
     uputstva i opisi alata) i ostale (najcesce raniji krugovi istog razgovora/agenta).
  B. Ono sto vazi za kapacitet: u svakom trenutku, koliko RAZLICITIH blokova drze istovremeno aktivni zahtevi,
     prema zbiru njihovih blokova. Aktivan = stigao u poslednjih W sekundi (W = 30, 120, 600 s: koliko dugo
     agent drzi kontekst izmedju krugova). Odnos <1 znaci da deljenje stedi memoriju; 1 = nema deljenja.
  C. Isto za model roja (swarm_sim, K1 D-64 Quad u radnoj tacki): KV + stanje sa i bez deljenog prefiksa.
Upotreba: python3 prefix_share.py PUTANJA/DO/traces   (tragovi nisu u repozitorijumu; ~3 MB do 4 MB po fajlu)
Izlaz: results/prefix_share.csv
"""
import bisect, csv, json, os, sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
TRACES = ("toolagent_trace.jsonl", "conversation_trace.jsonl", "synthetic_trace.jsonl")
POP = 20            # blok je "javni" ako ga koristi bar ovoliko razlicitih zahteva
WINDOWS = (30, 120, 600)


def load(path):
    return [json.loads(l) for l in open(path)]


def measure(reqs):
    reqs = sorted(reqs, key=lambda q: q["timestamp"])
    use = Counter(h for q in reqs for h in set(q["hash_ids"]))
    seen = set(); hit = hit_pub = tot = 0
    first = Counter()
    for q in reqs:
        hs = q["hash_ids"]; tot += len(hs)
        for i, h in enumerate(hs):
            if h in seen:
                hit += 1
                if use[h] >= POP:
                    hit_pub += 1
        seen.update(hs)
        first[hs[0] if hs else None] += 1
    # duzina zajednickog pocetka sa najslicnijim ranijim zahtevom (u blokovima) — gruba slika strukture
    out = dict(requests=len(reqs), avg_blocks=round(tot / len(reqs), 1),
               hit_all=round(hit / tot, 3), hit_public=round(hit_pub / tot, 3), hit_private=round((hit - hit_pub) / tot, 3),
               top_first_block_share=round(first.most_common(1)[0][1] / len(reqs), 3))
    ts = [q["timestamp"] / 1000.0 for q in reqs]
    for W in WINDOWS:
        ratios = []; conc = []
        step = max(1, len(reqs) // 400)          # ~400 trenutaka kroz sat
        for i in range(0, len(reqs), step):
            t = ts[i]
            j = bisect.bisect_left(ts, t - W)
            act = reqs[j:i + 1]
            s_ = sum(len(q["hash_ids"]) for q in act)
            if s_ == 0:
                continue
            u = len(set(h for q in act for h in q["hash_ids"]))
            ratios.append(u / s_); conc.append(len(act))
        ratios.sort(); conc.sort()
        out[f"mem_ratio_W{W}_median"] = round(ratios[len(ratios) // 2], 3)
        out[f"mem_ratio_W{W}_p90"] = round(ratios[int(len(ratios) * 0.9)], 3)
        out[f"active_W{W}_median"] = conc[len(conc) // 2]
    return out


def model_ratio():
    """Odnos memorije za KV + stanje u modelu roja sa i bez deljenog prefiksa (K1 Quad, radna tacka)."""
    sys.path.insert(0, HERE)
    import phase_util as pu, node14_levers as nl, swarm_sim as s
    name, job = pu.devices()[0]
    ag = json.load(open(nl.CACHE))[nl.jkey(job)]
    w = s.MX.get("w_bytes_total", None)
    res = {}
    for sc in ("8k", "64k", "alati 512"):
        a, _ = pu.measure("k1", job[1], sc, ag[sc])
        b, _ = pu.measure("k1", job[1][:5] + [[("share", False)]], sc, ag[sc])
        res[sc] = (a["mem_peak_GB"], b["mem_peak_GB"])
    return res


def main():
    d = sys.argv[1] if len(sys.argv) > 1 else "/home/claude/kvcache-ai/mooncake/FAST25-release/traces"
    rows = []
    for f in TRACES:
        p = os.path.join(d, f)
        if not os.path.exists(p):
            continue
        m = measure(load(p)); m = dict(trace=f.replace("_trace.jsonl", ""), **m); rows.append(m)
        print(m)
    out = os.path.join(HERE, "results", "prefix_share.csv")
    with open(out, "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(rows[0])); wr.writeheader(); wr.writerows(rows)
    print("zapisano:", out)
    mr = model_ratio()
    for sc, (a, b) in mr.items():
        print(f"model roja {sc:9}: memorija sa deljenjem {a} GB, bez {b} GB")


if __name__ == "__main__":
    main()
