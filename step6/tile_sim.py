#!/usr/bin/env python3
"""CRYODYNE korak 6a + 8a: raspored atencije iz kompajlera i simulacija jednog polja rev C po dogadjajima.

Polje rev C: dva sistolicka niza 64x64 (ARR0, ARR1), jedna deljena vektorska jedinica (VU), jedan DMA
dovod iz mreze na cipu, SRAM sa B banaka. Svaki niz obradjuje svoj blok upita (tok, stream) jedne KV glave:
za svaki KV blok b redom: LD(b) dovod K/V -> QK(b) na nizu -> SM(b) softmax na VU -> PV(b) na nizu.

Korak 8a (kompajler) daje dve stvari: (1) raspored - redosled i preklapanje operacija, i (2) dodelu SRAM
banaka baferima. Uporedjuju se:
  - "redom":        bez preklapanja unutar toka (QK, SM, PV, LD jedno za drugim)
  - "ping-pong":    lista spremnih operacija, preklapanje (QK(b+1) dok VU radi SM(b)), dvostruki K/V bafer
  - banke "kompajler": svaki bafer u svojoj grupi banaka (bez konflikata)
  - banke "hes":     adrese rasute po bankama (slucajno), konflikti usporavaju operacije koje se poklope

Trajanja operacija su iz step4/attn_tile_model.py (formula potvrdjena simulacijom po taktu). Model konflikta
(pretpostavka): operacija koja deli banke sa operacijom koja vec radi traje duze za 0.5 x udeo deljenih banaka.
Rezultat: results/tile_sim.csv. Pokretanje: python3 tile_sim.py
"""
import csv, heapq, math, os, random, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "step4"))
from attn_tile_model import ws_gemm_cycles  # noqa: E402


def build_ops(n_streams, n_kb, M, d, Bc, vec_ops, dma_Bcyc, sm_ops=8):
    c_qk, _ = ws_gemm_cycles(M, d, Bc); c_pv, _ = ws_gemm_cycles(M, Bc, d)
    c_sm = math.ceil(M * Bc * sm_ops / vec_ops) + math.ceil(M * d * 2 / vec_ops)
    c_ld = math.ceil(2 * Bc * d / dma_Bcyc)                  # FP8 K i V
    ops = {}
    for s in range(n_streams):
        for b in range(n_kb):
            ops[(s, "LD", b)] = dict(res="DMA", dur=c_ld, deps=[(s, "PV", b - 2)] if b >= 2 else [],
                                     buf=[f"kv{s}_{b % 2}"])
            ops[(s, "QK", b)] = dict(res=f"ARR{s}", dur=c_qk, deps=[(s, "LD", b)], buf=[f"q{s}", f"kv{s}_{b % 2}", f"s{s}_{b % 2}"])
            ops[(s, "SM", b)] = dict(res="VU", dur=c_sm, deps=[(s, "QK", b)], buf=[f"s{s}_{b % 2}", f"o{s}"])
            ops[(s, "PV", b)] = dict(res=f"ARR{s}", dur=c_pv, deps=[(s, "SM", b)] + ([(s, "PV", b - 1)] if b else []),
                                     buf=[f"s{s}_{b % 2}", f"kv{s}_{b % 2}", f"o{s}"])
    return ops, dict(qk=c_qk, pv=c_pv, sm=c_sm, ld=c_ld)


def bank_map(ops, n_banks, mode, rng):
    bufs = sorted({b for o in ops.values() for b in o["buf"]})
    if mode == "kompajler":                     # disjunktne grupe banaka po baferu (ako ima dovoljno banaka)
        per = max(1, n_banks // len(bufs))
        return {b: set(range(i * per, (i + 1) * per)) if (i + 1) * per <= n_banks else {i % n_banks}
                for i, b in enumerate(bufs)}
    return {b: set(rng.sample(range(n_banks), max(1, n_banks // 4))) for b in bufs}   # hes: rasuto


def simulate(n_streams=2, n_kb=64, M=512, d=256, Bc=256, vec_ops=256, dma_Bcyc=44.0, sched="ping-pong",
             banks="kompajler", n_banks=32, seed=0):
    rng = random.Random(seed)
    ops, durs = build_ops(n_streams, n_kb, M, d, Bc, vec_ops, dma_Bcyc)
    bmap = bank_map(ops, n_banks, banks, rng)
    done = {}; running = []; free_at = {}; t = 0.0
    pending = set(ops)
    order = sorted(ops, key=lambda k: (k[2], ["LD", "QK", "SM", "PV"].index(k[1]), k[0]))
    stream_busy_until = {s: 0.0 for s in range(n_streams)}
    while pending:
        started = False
        for k in order:
            if k not in pending:
                continue
            o = ops[k]
            if any(dep not in done or done[dep] > t for dep in o["deps"]):
                continue
            if free_at.get(o["res"], 0.0) > t:
                continue
            if sched == "redom" and stream_busy_until[k[0]] > t:
                continue
            # konflikt banaka sa operacijama koje upravo rade
            mine = set().union(*(bmap[b] for b in o["buf"]))
            others = set()
            for (end, kk) in running:
                if end > t:
                    others |= set().union(*(bmap[b] for b in ops[kk]["buf"]))
            share = len(mine & others) / max(1, len(mine))
            dur = o["dur"] * (1 + 0.5 * share)
            end = t + dur
            free_at[o["res"]] = end; done[k] = end; pending.discard(k)
            heapq.heappush(running, (end, k)); started = True
            if sched == "redom":
                stream_busy_until[k[0]] = end
        if not started:
            nxt = [e for e, _ in running if e > t] + [v for v in free_at.values() if v > t] + \
                  [v for v in stream_busy_until.values() if v > t]
            if not nxt:
                raise RuntimeError("zastoj u rasporedu")
            t = min(nxt)
        while running and running[0][0] <= t:
            heapq.heappop(running)
    makespan = max(done.values())
    useful = n_streams * n_kb * 2 * M * d * Bc
    eff = useful / (n_streams * 64 * 64 * makespan)
    return dict(sched=sched, banks=banks, n_banks=n_banks, vec_ops=vec_ops, dma_Bcyc=dma_Bcyc,
                makespan=round(makespan), eff=round(eff, 3), **{f"c_{k}": v for k, v in durs.items()})


def main():
    rows = []
    print("Polje rev C: 2 niza 64x64, deljena VU, 64 KV bloka po toku (Bc=256, ~16k tokena konteksta po bloku upita)")
    cases = [
        dict(sched="redom", banks="kompajler"),
        dict(sched="ping-pong", banks="kompajler"),
        dict(sched="ping-pong", banks="hes"),
        dict(sched="ping-pong", banks="hes", n_banks=64),
        dict(sched="ping-pong", banks="kompajler", vec_ops=128),
        dict(sched="ping-pong", banks="kompajler", vec_ops=512),
        dict(sched="ping-pong", banks="kompajler", dma_Bcyc=22.0),
        dict(sched="ping-pong", banks="kompajler", dma_Bcyc=11.0),
        dict(sched="redom", banks="hes"),
    ]
    for c in cases:
        r = simulate(**c); rows.append(r)
        print(f"  raspored {r['sched']:9} banke {r['banks']:9} ({r['n_banks']:2})  VU {r['vec_ops']:3} op/takt  "
              f"dovod {r['dma_Bcyc']:4} B/takt  ->  efikasnost {r['eff']:.3f}")
    print(f"  trajanja jedne operacije (taktova): QK {rows[0]['c_qk']}, PV {rows[0]['c_pv']}, softmax {rows[0]['c_sm']}, dovod {rows[0]['c_ld']}")
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "tile_sim.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print("zapisano: results/tile_sim.csv")


if __name__ == "__main__":
    main()
