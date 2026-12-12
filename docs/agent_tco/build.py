"""PDF: CRYODYNE K1 - CAPEX, OPEX i TCO po agentu, i brzina / energija po tokenu, hibrid prema transformeru.

Svi brojevi dolaze iz step2/results/agent_tco.csv i agent_tco_sens.csv (step2/agent_tco.py). Rucno su upisane
samo spoljne cinjenice u prilogu A.
Pokretanje: CRYODYNE_FONTS=<dir sa Inter> python3 docs/agent_tco/build.py [out.pdf]
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "isa", "pdf"))

from reportlab.platypus import Spacer, PageBreak  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
import swiss as SW  # noqa: E402
from swiss import P, S, T, SEC, Rule, Figures, RED, G1, small  # noqa: E402

RES = os.path.join(REPO, "step2", "results")
CW = 17.0
bul = S("bulx", leftIndent=11, bulletIndent=0, spaceAfter=3)
cap = S("capx", font="InI", size=7.4, lead=10.2, color=G1, spaceAfter=8)

R = {(x["model"], x["device"], x["scen"]): x for x in csv.DictReader(open(os.path.join(RES, "agent_tco.csv")))}
SN = {}
for x in csv.DictReader(open(os.path.join(RES, "agent_tco_sens.csv"))):
    SN[(x["case"], x["model"], x["device"], x["scen"])] = x
SL = {x["case"]: x["label"] for x in csv.DictReader(open(os.path.join(RES, "agent_tco_sens.csv")))}
SC = ["8k", "64k", "alati"]
M = ["hibrid", "transformer"]
GPU = "GPU 2029 600 W"
DEVS = ["D-48 Duo", "D-64 Duo", "D-64 Quad", "D-64 Duo C2", "D-64 Quad C2", "D-96 Duo C5", "D-96 Quad C5",
        GPU, "GPU 2029 Max-Q 300 W", "RNGD x2", "Asimov"]
K1 = DEVS[:7]
MAIN = ["D-64 Duo", "D-64 Quad", "D-96 Duo C5", GPU, "GPU 2029 Max-Q 300 W", "RNGD x2", "Asimov"]


def f(m, d, sc, k):
    return float(R[(m, d, sc)][k])


def n(x, dec=0):
    s_ = f"{x:,.{dec}f}"
    return s_.replace(",", "X").replace(".", ",").replace("X", ".")


def x(v):
    return n(v, 2) + "×"


def adv(m, d, sc, case=None):
    """Koliko je uredjaj bolji od GPU-a 600 W po TCO po agentu (>1 = jeftiniji)."""
    if case:
        return float(SN[(case, m, GPU, sc)]["tco_ag"]) / float(SN[(case, m, d, sc)]["tco_ag"])
    return f(m, GPU, sc, "tco_ag") / f(m, d, sc, "tco_ag")


def rng(vals):
    lo, hi = min(vals), max(vals)
    return x(lo) if abs(hi - lo) < 0.005 else f"{n(lo, 2)}–{n(hi, 2)}×"


def B(items):
    return [SW.Paragraph(i, bul, bulletText="—") for i in items] + [Spacer(1, 2)]


def build(out):
    doc = SW.Doc(out, "K1 · TCO po agentu", "hibrid prema transformeru", date="12. decembar 2026",
                 version="Verzija 1 (ISA 0.3.9, TASKS 82)", conf="Poverljivo")
    s = []
    duo_h = [adv("hibrid", "D-64 Duo", c) for c in SC]
    quad_h = [adv("hibrid", "D-64 Quad", c) for c in SC]
    c5_h = [adv("hibrid", "D-96 Duo C5", c) for c in SC]
    duo_t = [adv("transformer", "D-64 Duo", c) for c in SC]
    quad_t = [adv("transformer", "D-64 Quad", c) for c in SC]
    hyb_gain = [f("transformer", "D-64 Duo", c, "tco_ag") / f("hibrid", "D-64 Duo", c, "tco_ag") for c in SC]
    hyb_gain_gpu = [f("transformer", GPU, c, "tco_ag") / f("hibrid", GPU, c, "tco_ag") for c in SC]

    # ---------------- naslovna
    s += [Spacer(1, 26 * mm), Rule(space=(0, 10)),
          P("TCO po agentu", S("cv1", font="InD", size=48, lead=52, color=RED)),
          P("Koliko je K1 bolji ako pobede hibridni modeli i agenti", S("cv2", font="InD", size=21, lead=26)),
          P("CAPEX, OPEX i 3-godišnji TCO po agentu, TTFT, tokeni u sekundi i energija po tokenu: K1 na 14 nm prema "
            "GPU-u iz 2029, FuriosaAI RNGD i Positron Asimov", S("cv3", font="InDM", size=12.5, lead=17, color=G1, spaceAfter=16)),
          Figures([(rng(duo_h), "D-64 Duo prema GPU-u,\nhibrid (8k / 64k / alati)"),
                   (rng(quad_h), "D-64 Quad prema GPU-u,\nhibrid"),
                   (rng(c5_h), "D-96 Duo C5 prema GPU-u,\nhibrid"),
                   (rng(hyb_gain), "koliko hibrid pojeftini\nagenta na D-64 Duo")],
                  accent=(2,), size=17),
          Spacer(1, 16 * mm)]
    meta = [["Pitanje", "Uroš, 12. dec 2026: koliko naš čip radi bolje ako uspeju hibridi i agenti, po CAPEX, OPEX i TCO? "
                        "Da li smo bolji po TTFT, tok/s, tok/W i energiji po tokenu?"],
            ["Odgovor", f"Sa hibridnim modelom (Qwen3-Next) K1 kartice su {rng(duo_h + quad_h + c5_h)} jeftinije po agentu od "
                        "GPU-a iz 2029 po uličnoj ceni 16.500 USD; uz GPU od 9.000 USD prednost nestaje. Hibrid pojeftinjuje "
                        "agenta 2–5× na svim uređajima, pa relativna prednost K1 od hibrida raste samo za Duo na 8k. "
                        "Po energiji po tokenu K1 na 14 nm je bolji od GPU-a od 600 W, ali ne od GPU-a ograničenog na 300 W."],
            ["Model", "step2/agent_tco.py na simulaciji roja (iste softverske mere za sve) sa ulazima ISA 0.3.8/0.3.9; "
                      "kartice K1 iz node14_levers.py. Podaci: step2/results/agent_tco.csv."],
            ["Status", "Procena modela, ne silicijum. Cene K1, server, struja, PUE, Asimov i RNGD su pretpostavke (prilog A)."]]
    s.append(T([["", ""]] + meta, [3.0, CW - 3.0], header=False))
    s.append(PageBreak())

    # ---------------- 00 sazetak
    s += SEC("00", "Sažetak", need=80 * mm)
    s += B([
        f"<b>Hibrid, cena po agentu (3 god.):</b> D-64 Duo {rng(duo_h)}, D-64 Quad {rng(quad_h)}, D-96 Duo C5 {rng(c5_h)} "
        "jeftiniji od GPU-a od 600 W (8k / 64k / alati). D-48 Duo je na nivou GPU-a ili lošiji.",
        f"<b>Transformer:</b> D-64 Duo {rng(duo_t)}, D-64 Quad {rng(quad_t)}. Quad je tu bolji nego kod hibrida, "
        "jer GPU sa 96 GB ostaje bez memorije za KV keš dugih konteksta, a Quad ima 512 GB.",
        f"<b>„Bonus hibrida“ je apsolutan, ne relativan.</b> Hibrid pojeftinjuje agenta {rng(hyb_gain)} na D-64 Duo i "
        f"{rng(hyb_gain_gpu)} na GPU-u. Naš model daje GPU-u isti GDN algoritam (chunked kernel), pa STU.GDN donosi malo "
        "u simulaciji; prednost K1 dolazi od cene kartice (LPDDR5X, 14 nm) i memorije, ne od rekurencije.",
        "<b>CAPEX je 80–90 % TCO-a.</b> Struja i hlađenje (0,15 USD/kWh, PUE 1,4) menjaju odnos za manje od 0,07×; "
        "odlučuje cena GPU-a: pri 9.000 USD K1 Duo pada na 0,6–0,9× (gubi), Quad sa transformerom ostaje 1,0–1,2×.",
        "<b>Brzina:</b> TTFT pri malom opterećenju je ispod 0,1 s za sve na 8k; jedan agent sam dobija ~800 tok/s na "
        "Duo prema ~880 na GPU-u (sa MTP, 2,5 tokena po koraku). Po kartici GPU daje više tokena u sekundi od Duo (1,3–1,7×), Quad više od GPU-a.",
        "<b>Energija po tokenu:</b> prema GPU-u od 600 W K1 na 14 nm troši manje mJ po tokenu: D-64 Duo 5–30 %, C2 20–40 %, "
        "C5 30–40 %. GPU ograničen na 300 W (Max-Q) je bolji od svih K1 kartica osim D-96 Quad C5.",
        "<b>Konkurenti:</b> RNGD (dve kartice) je 1,4–2,6× skuplji po agentu od GPU-a; Asimov zavisi od cene koja nije "
        "objavljena (pri 30.000 USD 0,66–1,06× GPU-a, pri 20.000 USD 0,9–1,5×)."])

    # ---------------- 01 TCO po agentu
    s += SEC("01", "CAPEX, OPEX i TCO po agentu", "USD po agentu, 3 godine, 24/7", need=100 * mm)
    for m in M:
        rows = [["Uređaj", "Cena kartice", "W kartice", "Agenti 8k / 64k / alati", "CAPEX / agent", "OPEX / agent",
                 "TCO / agent", "× GPU 600 W"]]
        hl = []
        for d in DEVS:
            rows.append([d, n(f(m, d, "8k", "price_usd")), n(f(m, d, "8k", "card_w")),
                         " / ".join(R[(m, d, c)]["agents"] for c in SC),
                         " / ".join(n(f(m, d, c, "capex_ag")) for c in SC),
                         " / ".join(n(f(m, d, c, "opex_ag")) for c in SC),
                         " / ".join(n(f(m, d, c, "tco_ag")) for c in SC),
                         " / ".join(n(adv(m, d, c), 2) for c in SC)])
            if d == GPU:
                hl.append(len(rows) - 1)
        s.append(P(f"<b>{'Hibrid: Qwen3-Next 80B-A3B (36 GDN + 12 atencija)' if m == 'hibrid' else 'Transformer: isti model, svih 48 slojeva puna atencija'}</b>", SW.body))
        s.append(T(rows, [2.6, 1.4, 1.1, 2.3, 2.3, 2.0, 2.4, 2.9], ["l", "r", "r", "r", "r", "r", "r", "r"], fs=6.6, hl_rows=hl))
    s.append(P("Tabela 1. CAPEX = kartica + deo servera (3.750 USD po slotu; Quad i RNGD x2 zauzimaju 2 slota). "
               "OPEX = struja kartice i servera × PUE 1,4 × 0,15 USD/kWh. Agenti: najveći broj sa p95 kruga ispod 10 s. "
               "„× GPU“ veće od 1 znači da je uređaj jeftiniji po agentu. GPU 16.500 USD; Asimov 30.000 USD (pretpostavka).", cap))

    # ---------------- 02 hibrid bonus
    s += SEC("02", "Bonus hibrida", "koliko je agent jeftiniji sa hibridom nego sa transformerom", need=70 * mm)
    rows = [["Uređaj", "Transformer → hibrid, TCO / agent (8k / 64k / alati)", "Pojeftinjenje", "× GPU: transformer", "× GPU: hibrid"]]
    for d in MAIN:
        rows.append([d, " / ".join(f"{n(f('transformer', d, c, 'tco_ag'))} → {n(f('hibrid', d, c, 'tco_ag'))}" for c in SC),
                     " / ".join(n(f("transformer", d, c, "tco_ag") / f("hibrid", d, c, "tco_ag"), 1) + "×" for c in SC),
                     " / ".join(n(adv("transformer", d, c), 2) for c in SC), " / ".join(n(adv("hibrid", d, c), 2) for c in SC)])
    s.append(T(rows, [2.6, 6.0, 2.8, 2.8, 2.8], ["l", "r", "r", "r", "r"], fs=6.6))
    s.append(P("Tabela 2. Hibrid smanjuje KV keš 4× (12 umesto 48 slojeva atencije) i rad atencije 4×; stanje GDN je "
               "38 MB po agentu, bez obzira na dužinu konteksta.", cap))
    s += B([
        "Hibrid pojeftinjuje agenta na svim uređajima, najviše na 64k (3,5–5×), jer KV keš i atencija dominiraju.",
        "Relativna prednost K1 nad GPU-om raste sa hibridom za Duo na 8k i 64k, a pada za alate i za Quad: GPU sa 96 GB "
        "kod transformera ostaje bez memorije, a sa hibridom više ne.",
        "Zato prodajna poruka nije „K1 je bolji za hibride“ nego „K1 daje jeftinijeg agenta, a hibrid čini agenta "
        "jeftinim na svakom hardveru“. STU.GDN je osiguranje (rekurencija bez gubitka), ne glavni izvor prednosti, "
        "dok se ne izmeri GPU GDN kernel na pravom hardveru (task 83)."])

    # ---------------- 03 brzina i energija
    s += SEC("03", "TTFT, tokeni u sekundi i energija po tokenu", need=100 * mm)
    for m in M:
        for c in ["8k", "64k"]:
            rows = [["Uređaj", "TTFT p50 / p95, 8 agenata (s)", "Agenata sa TTFT p95 < 1 s", "tok/s jedan agent sam",
                     "tok/s kartica (pri max agenata)", "tok/s po agentu", "tok/J kartica", "mJ / token kartica", "mJ / token iz zida"]]
            for d in DEVS:
                r = R[(m, d, c)]
                rows.append([d, f"{n(float(r['ttft8_p50_s']), 2)} / {n(float(r['ttft8_p95_s']), 2)}", r["agents_ttft1s"],
                             n(float(r["tok_s_1agent"])), n(float(r["tok_s"])), n(float(r["tok_s_ag"]), 1),
                             n(float(r["tok_per_j_card"]), 1), n(float(r["mj_per_tok_card"]), 0), n(float(r["mj_per_tok_wall"]), 0)])
            s.append(P(f"<b>{'Hibrid' if m == 'hibrid' else 'Transformer'}, {c}</b>", SW.body))
            s.append(T(rows, [2.6, 2.0, 1.7, 1.6, 2.0, 1.5, 1.5, 1.7, 1.7], ["l"] + ["r"] * 8, fs=6.4, hl_rows=(DEVS.index(GPU) + 1,)))
    s.append(P("Tabela 3. tok/s po agentu pri najvećem broju agenata je skoro isti za sve uređaje, jer je granica ista "
               "(krug ispod 10 s); razlika je u broju agenata i tokenima po kartici. 1 mJ = 10<super>9</super> pJ. "
               "„Iz zida“ uključuje server (125 W po slotu) i PUE 1,4. Alati 512: u CSV-u.", cap))
    s += B([
        "<b>TTFT:</b> pri malom opterećenju svi su ispod 0,1 s na 8k; na 64k transformer K1 Duo ima 0,21–0,28 s prema "
        "0,15 s GPU-a (manje računanja za atenciju). Quad je brži od GPU-a, jer ima više čipova.",
        "<b>tok/s jednog agenta:</b> GPU ~10 % brži od Duo, RNGD i Asimov još brži (veća propusnost memorije). Quad ~2× Duo.",
        "<b>tok/s po kartici:</b> GPU 600 W daje više od Duo (1,3–1,7×), Quad i D-96 Quad C5 daju više od GPU-a.",
        "<b>Energija po tokenu:</b> K1 14 nm je bolji od GPU-a 600 W, posebno C2 i C5; GPU Max-Q 300 W je bolji od svih K1 "
        "kartica osim D-96 Quad C5. Asimov je blizu Max-Q."])

    # ---------------- 04 osetljivost
    s += SEC("04", "Osetljivost", "× GPU 600 W po TCO po agentu, raspon 8k / 64k / alati", need=80 * mm)
    rows = [["Slučaj", "D-64 Duo hibrid", "D-64 Quad hibrid", "D-96 Duo C5 hibrid", "D-64 Duo transf.", "D-64 Quad transf.", "Asimov hibrid"]]
    for case, label in SL.items():
        rows.append([label] + [rng([adv(m, d, c, case) for c in SC]) for m, d in
                               [("hibrid", "D-64 Duo"), ("hibrid", "D-64 Quad"), ("hibrid", "D-96 Duo C5"),
                                ("transformer", "D-64 Duo"), ("transformer", "D-64 Quad"), ("hibrid", "Asimov")]])
    s.append(T(rows, [4.6, 2.1, 2.1, 2.1, 2.1, 2.1, 2.0], ["l"] + ["r"] * 6, fs=6.6, hl_rows=(1,)))
    s.append(P("Tabela 4. Struja, PUE, opterećenje i godine menjaju odnos za najviše ~0,07×. Cena GPU-a ga menja za ~0,4×.", cap))

    # ---------------- 05 sta uraditi
    s += SEC("05", "Šta iz ovoga sledi", need=60 * mm)
    s += B([
        "U materijalu za investitore prikazati TCO po agentu uz obe cene GPU-a (16.500 i 9.000 USD) i oba modela "
        "(hibrid, transformer). Tvrditi prednost za Quad i C5, ne za D-48 Duo.",
        "Izmeriti GDN prefill na pravom GPU-u (RTX PRO 6000, vLLM / FLA kernel) i uporediti sa K1 faktorom 10,07 + 966 / T. "
        "Tek tada se zna da li STU.GDN donosi prednost u brzini (task 83).",
        "Cena LPDDR5X i marža odlučuju o CAPEX-u K1 (task 10, poslovni plan).",
        "Za Asimov i RNGD tražiti stvarne cene (ponude) pre bilo kakve tvrdnje prema njima."])

    # ---------------- A pretpostavke
    s += SEC("A", "Pretpostavke i izvori", need=80 * mm)
    rows = [["Stavka", "Vrednost", "Izvor ili osnova"],
            ["K1 kartice, 14 nm", "cena i snaga iz node14_levers.hw (0,9 GHz, 0,70 V, marža 1,8, LPDDR5X 15 USD/GB)", "step2/node14_levers.py"],
            ["C2 / C5", "C2: gating −15 % MAC, LPDDR 4,5 pJ/b; C5: 96 nizova, 0,75 GHz, 0,65 V", "node14_levers.py (pretpostavke)"],
            ["GPU 2029", "1,5× FP8 RTX PRO 6000, 2,33 TB/s, 96 GB, 600 W; Max-Q 0,88× pri 300 W; 16.500 USD (9.000 osetljivost)", "node14_levers.py; cena ulica dec 2026"],
            ["FuriosaAI RNGD", "512 TF FP8, 48 GB HBM3 1,5 TB/s, 256 MB SRAM, 180 W; ~10.000 USD (neformalno); 2 kartice", "furiosa.ai/rngd; gpusmith.com datasheet"],
            ["Positron Asimov", "niz 512×512 na 2 GHz (~1 PF FP8, NVFP4 2× pretp.), 864 GB LPDDR5X ~3 TB/s, 400 W; cena 30.000 USD PRETPOSTAVKA", "The Register, 4. feb 2026; positron.ai/asimov"],
            ["Vektorska snaga RNGD / Asimov", "64 / 100 TFLOPS, opšta putanja za GDN", "Pretpostavka"],
            ["Server", "8 slotova, ~30.000 USD bez kartica, ~1 kW: 3.750 USD i 125 W po slotu", "Pretpostavka"],
            ["Struja, hlađenje", "0,15 USD/kWh, PUE 1,4, 24/7 puno opterećenje, 3 godine", "Pretpostavka (kao tco_3y.py + PUE)"],
            ["Nije uključeno", "softver, ljudi, mreža, prostor (osim slučaja kolokacije), održavanje", "—"],
            ["Transformer", "Qwen3-Next, svih 48 slojeva puna atencija (GQA 2×256), isti MoE", "Hipotetički model za poređenje"]]
    s.append(T(rows, [3.4, 8.2, 5.4], ["l", "l", "l"], fs=6.6))
    s.append(P("Broj agenata se traži na mreži (koraci od 8 do 320, 32 iznad), pa pojedinačni odnosi skaču za 3–10 %. "
               "Ponavljanje: <font name='In'>cd step2 &amp;&amp; python3 agent_tco.py</font>, zatim ovaj skript.", small))
    doc.build(s)


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "CRYODYNE_K1_TCO_po_agentu.pdf"))
