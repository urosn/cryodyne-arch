#!/usr/bin/env python3
"""CRYODYNE korak 7c: veza cip-cip (C2C) za K1 - sopstveni SerDes protokol, Ethernet po uzoru na Tenstorrent,
ili RoCEv2 / Ultra Ethernet (model prvog reda, PRETPOSTAVKE su oznacene u tabeli A).

Pitanje (Uros, 12. dec 2026): da li task 37a (sopstveni protokol nad tri porta x8 na 32G) treba zameniti
Ethernet-om na cipu (MAC + PCS, 100/400G) sa lakim sopstvenim slojem iznad njega, tako da ista veza sluzi i
unutar kartice (scale-up) i izmedju kartica (scale-out), po potrebi i kroz obicne Ethernet svice.

Proverene cinjenice o Tenstorrent-u (izvori u docs/eth_c2c/README.md):
  Wormhole: 16 Ethernet jezgara po 100 Gb/s u svakom smeru (1,6 Tb/s po smeru), paket 16-1500 B,
            ~50 B zaglavlja; skok ~500-650 ns (merenje u tt-metal BasicEthernetGuide); Galaxy 32 cipa 4x8.
  Blackhole: 14 Ethernet jezgara (2 RISC-V svako), do 10-12 linkova po 400 Gb/s; Galaxy 4x8 2D torus bez svica.
  Protokol: TT-link = standardni Ethernet okvir + 16-B zaglavlje (adresa odredista + Go-Back-N ARQ);
            rutiranje (TT-Fabric) radi firmver na RISC-V jezgrima Ethernet bloka. Nema RDMA ni TCP/IP.

Izlaz: results/eth_c2c_*.csv. Pokretanje: python3 eth_c2c.py
"""
import csv
import itertools
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "results")

# ------------------------------------------------------------------ opcije veze (PRETPOSTAVKE, tabela A)
# gbs_port: korisni GB/s po smeru po portu od 8 linija; hop_ns: kasnjenje jednog skoka (PHY+PCS/FEC+kontroler+kabl)
# mm2_lane: SerDes po liniji (sa delom PLL-a); mm2_ctrl_port: kontroler (+MAC/PCS/FEC) po portu x8
# pj_bit: energija po prenetom bitu (SerDes + logika), w_idle_lane: snaga upaljene linije bez saobracaja
def eth_eff(payload=2048, hdr=16 + 14 + 4 + 8 + 12):     # K1-link 16 B + MAC 14 + FCS 4 + preambula 8 + IFG 12
    return payload / (payload + hdr)


OPT = {
    "A": dict(name="A: sopstveni protokol, 32G NRZ (sadasnji 37a)", lane_gbps=32.0, enc=128 / 130, proto=0.9,
              hop_ns=(80, 150), mm2_lane={14: 0.35, 22: 0.45}, mm2_ctrl_port={14: 0.25, 22: 0.35},
              pj_bit=6.0, w_idle_lane=0.12, ip_musd=(0.0, 0.0), hw_pw=12, sw_pw=10, switch="ne", fpga="GTM sirovo (Aurora-slicno)"),
    "B1": dict(name="B1: Ethernet 100GBASE-R (4x25G NRZ) + K1-link", lane_gbps=25.78125, enc=64 / 66 * 514 / 528 * 528 / 514,
               proto=eth_eff(), hop_ns=(250, 400), mm2_lane={14: 0.35, 22: 0.45}, mm2_ctrl_port={14: 0.95, 22: 1.3},
               pj_bit=7.0, w_idle_lane=0.13, ip_musd=(0.2, 0.6), hw_pw=16, sw_pw=13, switch="L2 (uz end-to-end retry)",
               fpga="QSFP56 + tvrdi Ethernet MAC"),
    "B2": dict(name="B2: Ethernet 400G (8x53G PAM4) + K1-link", lane_gbps=53.125, enc=64 / 66,
               proto=eth_eff(), hop_ns=(300, 450), mm2_lane={14: 0.65, 22: 0.85}, mm2_ctrl_port={14: 1.6, 22: 2.2},
               pj_bit=8.5, w_idle_lane=0.25, ip_musd=(0.3, 0.9), hw_pw=18, sw_pw=13, switch="L2 (uz end-to-end retry)",
               fpga="QSFP56 2x200G"),
    "C": dict(name="C: RoCEv2 / UEC (B1 + RDMA transport)", lane_gbps=25.78125, enc=1.0, proto=eth_eff(payload=4096, hdr=16 + 14 + 4 + 8 + 12 + 20 + 8 + 12 + 4),
              hop_ns=(1200, 2500), mm2_lane={14: 0.35, 22: 0.45}, mm2_ctrl_port={14: 0.95 + 4.0, 22: 1.3 + 5.5},
              pj_bit=8.5, w_idle_lane=0.13, ip_musd=(1.0, 3.0), hw_pw=55, sw_pw=40, switch="L3, svaki DC svic",
              fpga="QSFP56 + ERNIC/sopstveni"),
}
# Ethernet B1: 25,78125 Gb/s po liniji nosi 25 Gb/s MAC podataka (64b/66b + RS-FEC 528/514 su vec u liniji)
OPT["B1"]["enc"] = 25.0 / 25.78125
OPT["C"]["enc"] = 25.0 / 25.78125
OPT["B2"]["enc"] = 50.0 / 53.125

LANES_PORT, PORTS = 8, 3


def gbs_port(o):
    return o["lane_gbps"] * o["enc"] * o["proto"] * LANES_PORT / 8


# ------------------------------------------------------------------ saobracaj MoE (Qwen3-Next, D-48)
H, L_MOE, K_ACT, N_EXP = 2048, 48, 10, 512
TOK_S_CHIP = 18530 * 200 / 136 / 2       # izvestaj o interkonekciji (136 agenata, 18.530 tok/s Duo) skalirano na 200 agenata (ISA 0.3.8)
STEP_MS = 62.1                           # korak dekodiranja na granici (izvestaj o interkonekciji, 8k)
PEAK = 3.0                               # vrh = 3 x prosek (pretpostavka iz repozitorijuma)


def remote_chips(n):
    """Ocekivani broj DRUGIH cipova koje token pogadja (10 od 512 eksperata, ravnomerno)."""
    if n == 1:
        return 0.0
    distinct = n * (1 - (1 - 1 / n) ** K_ACT)
    p_local = 1 - (1 - 1 / n) ** K_ACT
    return distinct - p_local


def topo(name, n):
    """Graf: lista ivica (cvorovi 0..n-1 su cipovi, 'S*' je svic) i broj portova po cipu po ivici."""
    E = []
    if name == "puna mreza":
        E = [(a, b) for a, b in itertools.combinations(range(n), 2)]
    elif name == "prsten":
        E = [(i, (i + 1) % n) for i in range(n)]
    elif name == "2D torus 4x8":
        r, c = 4, 8
        for i in range(r):
            for j in range(c):
                E.append((i * c + j, i * c + (j + 1) % c)); E.append((i * c + j, ((i + 1) % r) * c + j))
    elif name == "svic":
        E = [(i, "S") for i in range(n)]
    return E


def max_link_load(E, n):
    """Ravnomerni all-to-all, 1 jedinica od svakog cipa ka svakom drugom, najkraci putevi (ravnomerno podeljeni)."""
    adj = {}
    for a, b in E:
        adj.setdefault(a, []).append(b); adj.setdefault(b, []).append(a)
    load = {}
    hops_tot = 0
    for s in range(n):
        # BFS sa brojem najkracih puteva
        dist = {s: 0}; order = [s]; sig = {s: 1.0}; pred = {s: []}
        for u in order:
            for v in adj[u]:
                if v not in dist:
                    dist[v] = dist[u] + 1; order.append(v); sig[v] = 0.0; pred[v] = []
                if dist[v] == dist[u] + 1:
                    sig[v] += sig[u]; pred[v].append(u)
        delta = {v: 0.0 for v in order}
        for v in reversed(order):
            w = 1.0 if (isinstance(v, int) and v != s) else 0.0
            for u in pred[v]:
                f = (w + delta[v]) * sig[u] / sig[v]
                load[(u, v)] = load.get((u, v), 0.0) + f
                delta[u] += f
        hops_tot += sum(d for v, d in dist.items() if isinstance(v, int))
    avg_hops = hops_tot / (n * (n - 1))
    # skok kroz svic: cip->svic->cip su 2 ivice ali jedan "skok" cipa
    return max(load.values()), avg_hops


def main():
    os.makedirs(OUT, exist_ok=True)
    print("Kapacitet porta x8 (GB/s po smeru):")
    for k, o in OPT.items():
        print(f"  {k:3} {gbs_port(o):5.1f}  {o['name']}")

    # --- 1. topologije i saobracaj
    rows = []
    cases = [("Duo", 2, "puna mreza"), ("Quad", 4, "puna mreza"), ("8 cipova", 8, "prsten"), ("8 cipova", 8, "svic"),
             ("32 cipa", 32, "prsten"), ("32 cipa", 32, "2D torus 4x8"), ("32 cipa", 32, "svic")]
    for dev, n, tp in cases:
        E = topo(tp, n)
        ml, hops = max_link_load(E, n)
        ports_needed = {"puna mreza": n - 1, "prsten": 2, "2D torus 4x8": 4, "svic": 1}[tp]
        # paralelni portovi po ivici: koliko od 3 porta (24 linije) ide na svaku ivicu
        par = max(1, PORTS // ports_needed) if ports_needed <= PORTS else 0
        if tp == "svic":
            par = PORTS
        rc = remote_chips(n)
        egress = TOK_S_CHIP * L_MOE * rc * H * 2 * 2 / 1e9      # dispatch + combine, BF16, GB/s po cipu (prosek)
        per_pair = egress / (n - 1)
        link_avg = ml * per_pair
        link_peak = PEAK * link_avg
        row = dict(uredjaj=dev, cipova=n, topologija=tp, portova_potrebno=ports_needed, x8_po_ivici=par,
                   udaljenih_cipova_po_tokenu=round(rc, 2), ep_izlaz_cipa_gbs=round(egress, 1),
                   prosecno_skokova=round(hops, 2), najoptereceniji_link_vrh_gbs=round(link_peak, 1))
        for k, o in OPT.items():
            cap = par * gbs_port(o)
            if tp == "svic" and k == "A":
                cap = 0                                        # sopstveni protokol ne prolazi kroz Ethernet svic
            hop = sum(o["hop_ns"]) / 2 + (0 if tp != "svic" else (250 if k != "C" else 600))
            lat_step = 2 * L_MOE * hops * hop / 1e6            # ms po koraku dekodiranja
            row[f"{k}_iskoriscenje"] = round(link_peak / cap, 2) if cap else None
            row[f"{k}_kasnjenje_koraka_pct"] = round(100 * lat_step / STEP_MS, 2)
        rows.append(row)
    with open(os.path.join(OUT, "eth_c2c_topologije.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print("\nEP all-to-all, 8k, vrh 3x:")
    for r in rows:
        print(f"  {r['uredjaj']:9} {r['topologija']:13} port/ivica {r['x8_po_ivici']} skokova {r['prosecno_skokova']:4} "
              f"vrh {r['najoptereceniji_link_vrh_gbs']:5} GB/s  A {r['A_iskoriscenje']}  B1 {r['B1_iskoriscenje']}  "
              f"B2 {r['B2_iskoriscenje']}  kasn. A/B1/C {r['A_kasnjenje_koraka_pct']}/{r['B1_kasnjenje_koraka_pct']}/{r['C_kasnjenje_koraka_pct']} %")

    # --- 2. povrsina, snaga, agenti po vatu (kartice sa 14 nm iso-clock, ISA 0.3.8)
    cards = {}
    for r in csv.DictReader(open(os.path.join(HERE, "..", "step2", "results", "node14_levers.csv"))):
        if "iso-clock" in r["scenario"] or "reference" in r["scenario"]:
            cards[(r["card"], int(r["node"]))] = (float(r["card_w"]), float(r["die_mm2"]), float(r["per_w_x_gmean"]),
                                                    int(r["card"].endswith("Quad")) and 4 or 2)
    rows2 = []
    for k, o in OPT.items():
        for node in (14, 22):
            mm2 = PORTS * (LANES_PORT * o["mm2_lane"][node] + o["mm2_ctrl_port"][node])
            lanes = PORTS * LANES_PORT
            w_idle = lanes * o["w_idle_lane"]
            w_full = lanes * o["lane_gbps"] * o["pj_bit"] / 1000      # sve linije pune, jedan smer (TX ovog cipa + RX)
            w_typ = w_idle + 0.1 * (w_full - w_idle)                    # prosek ~10 % iskoriscenja (EP 8k)
            for card in ("D-48 Duo", "D-64 Quad"):
                cw, die, pw, chips = cards[(card, node)]
                dA = PORTS * (LANES_PORT * OPT["A"]["mm2_lane"][node] + OPT["A"]["mm2_ctrl_port"][node])
                wA = PORTS * LANES_PORT * OPT["A"]["w_idle_lane"]
                wA = wA + 0.1 * (PORTS * LANES_PORT * OPT["A"]["lane_gbps"] * OPT["A"]["pj_bit"] / 1000 - wA)
                dw = chips * (w_typ - wA)
                rows2.append(dict(opcija=k, cvor_nm=node, kartica=card, c2c_mm2_po_cipu=round(mm2, 1),
                                  razlika_mm2_prema_A=round(mm2 - dA, 1), udeo_die_pct=round(100 * mm2 / die, 1),
                                  c2c_w_tipicno_po_cipu=round(w_typ, 1), c2c_w_puno_po_cipu=round(w_full, 1),
                                  kartica_w=round(cw), razlika_w_kartice=round(dw, 1),
                                  agenti_po_w_x_gpu=round(pw * cw / (cw + dw), 3),
                                  agenti_po_w_promena_pct=round(100 * (cw / (cw + dw) - 1), 2),
                                  kapacitet_porta_gbs=round(gbs_port(o), 1), ip_licenca_musd=f"{o['ip_musd'][0]}-{o['ip_musd'][1]}",
                                  rtl_tim_ned=o["hw_pw"], softver_tim_ned=o["sw_pw"], kroz_svic=o["switch"], fpga=o["fpga"]))
    with open(os.path.join(OUT, "eth_c2c_cena.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows2[0].keys())); w.writeheader(); w.writerows(rows2)
    print("\nPovrsina / snaga / agenti po W (3 porta x8 po cipu):")
    for r in rows2:
        print(f"  {r['opcija']:3} {r['cvor_nm']} nm {r['kartica']:9} {r['c2c_mm2_po_cipu']:5} mm2 (+{r['razlika_mm2_prema_A']:4}) "
              f"{r['udeo_die_pct']:4} % die  {r['c2c_w_tipicno_po_cipu']:4} W tip.  kartica {r['kartica_w']} W "
              f"dW {r['razlika_w_kartice']:5}  ag/W {r['agenti_po_w_x_gpu']} ({r['agenti_po_w_promena_pct']} %)")


if __name__ == "__main__":
    main()
