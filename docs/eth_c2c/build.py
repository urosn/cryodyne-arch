"""PDF: CRYODYNE K1 - Ethernet kao veza cip-cip (po uzoru na Tenstorrent) prema sopstvenom SerDes protokolu i RoCEv2 / UEC.

Brojevi dolaze iz step7/results/eth_c2c_topologije.csv i eth_c2c_cena.csv (step7/eth_c2c.py) i iz
step2/results/node14_levers.csv. Spoljne cinjenice su u prilogu A sa izvorima.
Pokretanje: CRYODYNE_FONTS=<dir sa Inter> python3 docs/eth_c2c/build.py [izlaz.pdf]
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "isa", "pdf"))
sys.path.insert(0, os.path.join(REPO, "step7"))

from reportlab.platypus import Spacer, PageBreak  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
import swiss as SW  # noqa: E402
from swiss import P, S, T, SEC, Rule, Figures, RED, G1  # noqa: E402
import eth_c2c as M  # noqa: E402

CW = 17.0
bul = S("bulx", leftIndent=11, bulletIndent=0, spaceAfter=3)
num = S("numx", leftIndent=13, bulletIndent=0, spaceAfter=3)
cap = S("capx", font="InI", size=7.4, lead=10.2, color=G1, spaceAfter=8)
RES = os.path.join(REPO, "step7", "results")
TOP = list(csv.DictReader(open(os.path.join(RES, "eth_c2c_topologije.csv"))))
COST = {(r["opcija"], int(r["cvor_nm"]), r["kartica"]): r for r in csv.DictReader(open(os.path.join(RES, "eth_c2c_cena.csv")))}


def B(items):
    return [SW.Paragraph(i, bul, bulletText="—") for i in items] + [Spacer(1, 2)]


def N(items):
    return [SW.Paragraph(t, num, bulletText=f"{i + 1}.") for i, t in enumerate(items)] + [Spacer(1, 2)]


def c(x):
    return str(x).replace(".", ",")


def u(v):
    if v in ("", "None", None):
        return "ne može"
    return f"{float(v) * 100:.0f} %"


def build(out):
    doc = SW.Doc(out, "K1 · Ethernet C2C", "Veza čip–čip", date="12. decembar 2026", version="Verzija 1", conf="Poverljivo")
    s = []
    pA, pB1, pB2 = (M.gbs_port(M.OPT[k]) for k in ("A", "B1", "B2"))
    b1 = COST[("B1", 14, "D-48 Duo")]; b2 = COST[("B2", 14, "D-48 Duo")]; cc = COST[("C", 14, "D-48 Duo")]
    a14 = COST[("A", 14, "D-48 Duo")]

    # ---------------------------------------------------------------- naslovna
    s += [Spacer(1, 24 * mm), Rule(space=(0, 10)),
          P("Ethernet između čipova", S("cv1", font="InD", size=44, lead=50, color=RED)),
          P("Da li K1 treba da radi kao Tenstorrent: Ethernet na čipu i lagan sopstveni protokol iznad njega",
            S("cv2", font="InD", size=19, lead=24)),
          P("Poređenje sa sadašnjim planom (sopstveni protokol na 32G SerDes-u, task 37a) i sa RoCEv2 / Ultra Ethernet-om",
            S("cv3", font="InDM", size=12, lead=17, color=G1, spaceAfter=16)),
          Figures([(f"{c(round(pA, 1))}", "GB/s po portu x8,\nsopstveni 32G"),
                   (f"{c(round(pB1, 1))}", "GB/s po portu x8,\nEthernet 2×100G"),
                   (f"+{c(b1['razlika_mm2_prema_A'])} mm²", "Ethernet MAC/PCS/FEC\nna 14 nm, po čipu"),
                   (f"{c(b1['agenti_po_w_promena_pct'])} %", "agenti po vatu\n(D-48 Duo, 14 nm)")], accent=(1,), size=19),
          Spacer(1, 14 * mm)]
    meta = [["Pitanje", "Uroš, 12. decembar 2026: kako je Tenstorrent rešio vezu između čipova (preko RoCEv2?) i da li K1 "
                        "treba da pređe na takav model."],
            ["Odgovor u jednom redu", "Tenstorrent ne koristi RoCEv2: koristi Ethernet PHY i MAC na čipu i sopstveno zaglavlje od 16 B "
                                      "sa ponavljanjem (Go-Back-N), bez RDMA i bez TCP/IP. Za K1 preporuka je isti princip u blažem obliku: "
                                      "isti 32G SerDes, jedan sloj veze (K1-link) i dva načina okvira, sirov unutar kartice i Ethernet "
                                      "100GBASE-R na kablovima. RoCEv2 ne."],
            ["Model", "step7/eth_c2c.py: kapacitet porta, all-to-all za MoE (Qwen3-Next, 8k, vrh 3× prosek) na 2–32 čipa, "
                      "površina, snaga i agenti po vatu iz step2/results/node14_levers.csv (ISA 0.3.8)."],
            ["Status", "Model prvog reda. Činjenice o Tenstorrent-u su proverene na webu 12. decembra 2026 (prilog A). "
                       "Površina, snaga i cena IP-a su PROCENE dok ne stigne ponuda dobavljača (stavka 7 u TASKS.md)."]]
    s.append(T([["", ""]] + meta, [3.4, CW - 3.4], header=False))
    s.append(PageBreak())

    # ---------------------------------------------------------------- 00 sazetak
    s += SEC("00", "Sažetak", need=80 * mm)
    s += N([
        "<b>Tenstorrent nije RoCEv2.</b> Wormhole ima 16 Ethernet jezgara po 100 Gb/s, Blackhole 14 jezgara (do 12 aktivnih, "
        "400 Gb/s po linku). Ethernet kontroler radi u „TT-link“ načinu: standardni Ethernet okvir plus 16 B zaglavlja sa "
        "adresom odredišta i rednim brojevima za Go-Back-N. Rutiranje između čipova (TT-Fabric) radi firmver na RISC-V jezgrima "
        "u svakom Ethernet bloku. Galaxy je 32 čipa u 2D mreži / torusu, <b>bez svičeva</b>; isti portovi spajaju i servere.",
        f"<b>Isti SerDes, nešto manje propusnosti.</b> Ethernet 100GBASE-R koristi 25,78 Gb/s po liniji, pa port od 8 linija nosi "
        f"{c(round(pB1, 1))} GB/s po smeru umesto {c(round(pA, 1))} GB/s sopstvenog protokola na 32G (−{(1 - pB1 / pA) * 100:.0f} %). "
        f"Za EP unutar Duo i Quad kartice to nije važno: najopterećeniji link je na {u(TOP[0]['B1_iskoriscenje'])} (Duo) i "
        f"{u(TOP[1]['B1_iskoriscenje'])} (Quad) kapaciteta na vrhu.",
        f"<b>Cena na čipu je mala.</b> Tri porta x8 sa šest Ethernet MAC/PCS/RS-FEC blokova od 100G: +{c(b1['razlika_mm2_prema_A'])} mm² "
        f"na 14 nm (ukupno {c(b1['c2c_mm2_po_cipu'])} mm², {c(b1['udeo_die_pct'])} % čipa) i ~0,1–0,2 W po čipu. Agenti se ne menjaju; "
        f"agenti po vatu {c(b1['agenti_po_w_promena_pct'])} %. 400G PAM4 (B2) bi bio +{c(b2['razlika_mm2_prema_A'])} mm² i "
        f"{c(b2['agenti_po_w_promena_pct'])} % po vatu, a PAM4 SerDes na 14 nm nije potvrđen.",
        "<b>Kašnjenje raste, ali ne smeta.</b> Skok preko Etherneta sa RS-FEC je ~250–400 ns umesto ~80–150 ns (Tenstorrent meri "
        "~500–650 ns, ali sa firmverom u putu). U EP-u je to 0,05 % koraka dekodiranja na Duo/Quad, i do 0,2 % kroz svič.",
        "<b>Pravi dobitak je izvan kartice.</b> K1 ima samo tri porta, pa ne može da napravi Tenstorrent-ov 2D torus (traži 4–8 portova). "
        "Iznad četiri čipa ostaje svič, a kroz Ethernet svič može samo Ethernet okvir. Sopstveni protokol se tu završava.",
        f"<b>RoCEv2 / UEC se ne isplati sada.</b> Dodaje ~{c(round(float(cc['razlika_mm2_prema_A']) - float(b1['razlika_mm2_prema_A']), 1))} mm² "
        "RDMA mašine, 1–3 M USD licence ili ~40 nedelja sopstvenog RTL-a i ~30 nedelja softvera (verbs, kontrola zagušenja), "
        "a K1 kartica i ovako drži ceo Qwen3-Next. Ostaje opcija za drugu generaciju, kroz UEC ili Broadcom-ov SUE / ESUN.",
        "<b>Test čip i FPGA dobijaju najviše.</b> Ethernet okvir znači da se test čip može priključiti na običnu 100G mrežnu "
        "karticu ili svič i gledati u Wireshark-u, a V80 ima četiri QSFP56 porta i tvrde Ethernet MAC blokove."])
    s.append(P("<b>Preporuka.</b> Zadržati jedan SerDes (višeprotokolni 32G, koji radi i 25,78G Ethernet) i jedan sloj veze "
               "K1-link (zaglavlje 16 B, redni brojevi, Go-Back-N, krediti, dva virtuelna kanala), nezavisan od okvira. Okvir ima "
               "dva načina, kao Tenstorrent (TT-link i „compliance“): <b>sirov 32G</b> unutar kartice, gde je brži, i <b>Ethernet "
               "100GBASE-R</b> na kablovima i kroz svič. Na test čipu jedan port x8 u oba načina. RoCEv2 ne raditi. Odluku o 400G "
               "PAM4 doneti tek sa ponudom za SerDes na 14 nm (task 79).", SW.body))

    # ---------------------------------------------------------------- 01 Tenstorrent
    s += SEC("01", "Kako to radi Tenstorrent", "provereno na javnim izvorima, 12. decembar 2026", need=90 * mm)
    rows = [["", "Wormhole (n150 / n300, Galaxy)", "Blackhole (p150, Galaxy)"],
            ["Ethernet po čipu", "16 jezgara, 100 Gb/s po smeru svako (1,6 Tb/s po smeru)", "14 jezgara, do 10–12 linkova po 400 Gb/s"],
            ["Ko obrađuje pakete", "1 RISC-V (ERISC) po Ethernet jezgru, ~150 KB L1", "2 RISC-V po Ethernet jezgru"],
            ["Okvir", "Ethernet MAC, paket 16–1500 B, ~50 B zaglavlja (14 B sirovo + 16 B TT + 16 B MAC + FEC)", "isto (TT-link)"],
            ["Pouzdanost", "TT-link: 16 B zaglavlja, adresa odredišta, Go-Back-N ARQ u hardveru", "isto"],
            ["Rutiranje", "TT-Fabric u firmveru, ravni rutiranja, zaobilaženje palih linkova", "isto; 2 linka po smeru + Z"],
            ["Topologija", "Galaxy 4×8 mreža, ivice slobodne za torus ili druge servere", "Galaxy 4×8, 2D torus, 14 QSFP-DD 800G po fioci"],
            ["Svič", "nema u mreži čipova", "nema; za korisnike 2× 200G kroz Broadcom NIC"],
            ["Kašnjenje", "~500–650 ns po skoku (prsten od 8: ~5,2 µs krug)", "nije objavljeno"],
            ["Memorija", "nema deljene adrese između čipova: samo eksplicitni prenosi", "isto"]]
    s.append(T(rows, [2.8, 7.2, 7.0], fs=7.0))
    s.append(P("Tabela 1. Izvori u prilogu A. Ethernet kontroler ima i „compliance“ način (čist Ethernet, greške rešava viši sloj); "
               "TT-Fabric traži TT-link.", cap))
    s.append(P("Dve stvari su važne za K1. Prvo, Tenstorrent ne prolazi kroz svičeve: Go-Back-N radi od linka do linka, a svič bi "
               "odbacio okvir bez ponavljanja. Drugo, njihov model zavisi od mnogo portova po čipu (16 na Wormhole-u): direktna "
               "mreža je jeftina samo kad svaki čip ima dovoljno linkova da bude i svič.", SW.body))

    # ---------------------------------------------------------------- 02 opcije
    s += SEC("02", "Četiri opcije za K1", "isti broj linija: tri porta po 8 linija po čipu", need=90 * mm)
    rows = [["Opcija", "Linija", "GB/s po portu x8", "Skok (ns)", "Kroz svič", "Licenca IP (M USD)", "RTL / softver (ned.)", "FPGA prototip"]]
    for k in ("A", "B1", "B2", "C"):
        o = M.OPT[k]; r = COST[(k, 14, "D-48 Duo")]
        rows.append([o["name"], f"{c(o['lane_gbps'])} Gb/s", c(r["kapacitet_porta_gbs"]), f"{o['hop_ns'][0]}–{o['hop_ns'][1]}",
                     o["switch"], r["ip_licenca_musd"].replace(".", ","), f"{o['hw_pw']} / {o['sw_pw']}", o["fpga"]])
    s.append(T(rows, [4.2, 1.5, 1.4, 1.3, 2.2, 1.6, 1.5, 3.3], ["l", "r", "r", "r", "l", "r", "r", "l"], fs=6.8, hl_rows=(2,)))
    s.append(P("Tabela 2. PROCENA (prilog B). Licenca SerDes-a je ista za sve opcije i nije uračunata. RTL i softver su "
               "nedelje rada tima za proizvod; A je task 37a (12 nedelja). Licenca za B1 se može zameniti sopstvenim RS-FEC-om "
               "(~8–10 nedelja više).", cap))
    s += B(["<b>A</b> je sadašnji plan: kodiranje 128b/130b, CRC i ponavljanje u kontroleru, bez FEC-a (kratki putevi na ploči).",
            "<b>B1</b> je Tenstorrent u malom: dva 100GBASE-R po portu x8 (4 linije po 25,78G, 64b/66b, RS-FEC 528/514) i K1-link "
            "iznad MAC-a. Isti SerDes kao A ako je višeprotokolni (32G PCIe 5 / 25G Ethernet), što je čest slučaj.",
            "<b>B2</b> je bliže Blackhole-u: 400G po portu sa 8 linija PAM4 od 53G. Duplo propusnosti, ali veći i skuplji SerDes "
            "i obavezan FEC.",
            "<b>C</b> je B1 sa RDMA transportom (RoCEv2 ili UEC): redovi parova, potvrde od kraja do kraja, kontrola zagušenja. "
            "Radi kroz svaki DC svič, ali je to mrežna kartica ugrađena u čip."])

    # ---------------------------------------------------------------- 03 saobracaj
    s += SEC("03", "Propusnost i kašnjenje za MoE", "Qwen3-Next, EP all-to-all, 8k, vrh = 3× prosek", need=95 * mm)
    rows = [["Uređaj", "Topologija", "Port x8 po ivici", "Skokova", "Vrh na linku GB/s", "A", "B1", "B2", "Kašnj. A / B1 / C"]]
    for r in TOP:
        rows.append([r["uredjaj"], r["topologija"], r["x8_po_ivici"] if r["x8_po_ivici"] != "0" else "—", c(r["prosecno_skokova"]),
                     c(r["najoptereceniji_link_vrh_gbs"]), u(r["A_iskoriscenje"]), u(r["B1_iskoriscenje"]), u(r["B2_iskoriscenje"]),
                     f"{c(r['A_kasnjenje_koraka_pct'])} / {c(r['B1_kasnjenje_koraka_pct'])} / {c(r['C_kasnjenje_koraka_pct'])} %"])
    s.append(T(rows, [1.6, 2.0, 1.4, 1.2, 1.9, 1.5, 1.5, 1.5, 2.6], ["l", "l", "r", "r", "r", "r", "r", "r", "r"], fs=6.9, hl_rows=(1, 2)))
    s.append(P("Tabela 3. IZRAČUNATO. Iskorišćenje = vrh na najopterećenijem linku / kapacitet; iznad 100 % link ne stiže. "
               f"Protok {M.TOK_S_CHIP:,.0f}".replace(",", ".") + " tokena/s po čipu (izveštaj o interkonekciji, 136 → 200 agenata D-48 Duo na 8k). "
               "Kašnjenje: 2 × 48 MoE slojeva × skokovi × skok, kao udeo koraka od 62 ms. „ne može“: K1 nema 4 porta za torus, "
               "a sopstveni protokol ne prolazi kroz Ethernet svič.", cap))
    s += B(["<b>Unutar kartice (Duo, Quad) sve tri opcije imaju rezervu.</b> B1 je na 22 % (Duo) i 62 % (Quad) na vrhu. "
            "TP na Quad-u (izveštaj o interkonekciji: vrh 25 GB/s pri 136 agenata, ~37 GB/s pri 200) ne staje ni u A ni u B1, "
            "nego samo u B2; podrazumevani PP (P-005) ne zavisi od toga.",
            "<b>Iznad četiri čipa topologija odlučuje, ne protokol.</b> Prsten od 8 ili 32 čipa ne nosi EP (3–23× preko kapaciteta). "
            "Torus 4×8 kao Galaxy traži četiri porta. Ostaje svič, a tamo sopstveni protokol ne prolazi.",
            "<b>Za Qwen3-Next (80B) EP preko kartica nije ni potreban:</b> Duo drži ceo model na svakom čipu. Saobraćaj između kartica "
            "je premeštanje sesija i KV-a i veći modeli u budućnosti. Zato je dobitak Etherneta pre svega standardno kabliranje i "
            "otklanjanje grešaka, ne broj agenata."])

    # ---------------------------------------------------------------- 04 cena
    s += SEC("04", "Površina, snaga i agenti po vatu", "tri porta x8 po čipu; kartice na 14 nm i 22 nm (ISA 0.3.8)", need=95 * mm)
    rows = [["Opcija", "Čvor", "C2C mm² po čipu", "Razlika prema A", "Udeo čipa", "W po čipu (tip. / puno)", "Kartica", "Agenti po W × GPU", "Promena"]]
    for k in ("A", "B1", "B2", "C"):
        for node in (14, 22):
            for card in ("D-48 Duo", "D-64 Quad"):
                r = COST[(k, node, card)]
                rows.append([k, f"{node} nm", c(r["c2c_mm2_po_cipu"]), f"+{c(r['razlika_mm2_prema_A'])}", f"{c(r['udeo_die_pct'])} %",
                             f"{c(r['c2c_w_tipicno_po_cipu'])} / {c(r['c2c_w_puno_po_cipu'])}", f"{card}, {r['kartica_w']} W",
                             c(r["agenti_po_w_x_gpu"]), f"{c(r['agenti_po_w_promena_pct'])} %"])
    s.append(T(rows, [1.0, 1.0, 1.7, 1.7, 1.4, 2.6, 3.2, 1.9, 1.6], ["l", "l", "r", "r", "r", "r", "l", "r", "r"], fs=6.8, hl_rows=(5, 6)))
    s.append(P("Tabela 4. PROCENA površine i snage (prilog B); kartice i agenti iz step2/results/node14_levers.csv (14 nm 0,9 GHz "
               "0,70 V i 22 nm referenca). Snaga „tipično“: upaljene linije + 10 % saobraćaja; Δ snage kartice = broj čipova × razlika "
               "prema A. Broj agenata se ne menja ni u jednoj opciji.", cap))
    s.append(P("Ethernet ne pomera ni površinu ni snagu na način koji se vidi u agentima po vatu. Jedina opcija sa merljivim "
               "gubitkom je B2 (PAM4 linije troše više i kad miruju): −2 % po vatu na 14 nm. RoCEv2 košta površinu (~+12 mm² više od B1), "
               "a ne snagu.", SW.body))

    # ---------------------------------------------------------------- 05 ISA i softver
    s += SEC("05", "Uticaj na ISA i softver", need=80 * mm)
    s += B(["<b>Unutar kartice ostaje kako je planirano u 37a:</b> broj čipa u adresama NOC.* (xcry_tileid [7:5], do 8 čipova) i "
            "CHIP_TILE_BASE u xcrysim-u. Okvir veze (sirov ili Ethernet) ISA ne vidi.",
            "<b>Izvan kartice treba novi DMA opis, ne nove instrukcije:</b> DMA.NET (ili polje u opisu DMA.2D) sa 16-bitnim brojem "
            "čvora umesto broja čipa; K1-link kontroler prevodi čvor u MAC adresu i port preko tabele koju puni drajver. Kao kod "
            "Tenstorrent-a, nema deljene memorije između kartica, samo eksplicitni prenosi i semafor na odredištu (V(s) posle potvrde, "
            "kao DMA.2D, task 62).",
            "<b>Softver:</b> biblioteka kolektiva (all-to-all, all-reduce, premeštanje sesija) je ista za A i B; Ethernet dodaje "
            "upravljanje linkom (obuka, MAC adrese, brojači grešaka) i zauzvrat daje alate koji već postoje (Wireshark, obični NIC "
            "kao drugi kraj). RoCEv2 bi tražio provajdera za rdma-core, redove parova i podešavanje kontrole zagušenja.",
            "<b>Kroz svič</b> Go-Back-N od linka do linka više ne važi; K1-link tada treba ponavljanje od kraja do kraja (isti "
            "redni brojevi, tajmer, mali prozor po odredištu). To je ~3–4 nedelje RTL-a više i uključuje se samo u Ethernet načinu."])

    # ---------------------------------------------------------------- 06 preporuka i plan
    s += SEC("06", "Preporuka i vreme", "test čip, FPGA i proizvod", need=95 * mm)
    rows = [["Br.", "Posao", "Agent", "Tim / partner"],
            ["77", "ODLUKA: okvir C2C = K1-link nad sirovim 32G (unutar kartice) i Ethernet 100GBASE-R (kablovi, svič); RoCEv2 ne", "—", "Uroš"],
            ["78", "Specifikacija K1-link (16 B zaglavlje, redni brojevi, Go-Back-N, krediti, 2 VC) i DMA.NET u xcry.yaml; model u xcrysim-u; zamenjuje protokol iz 37a", "~2,5 h", "~4 ned. više u 37a (ukupno ~16)"],
            ["79", "Upit za SerDes (dopuna stavke 7): višeprotokolni 32G + 25,78G Ethernet, opcija 53G PAM4; 100G MAC/PCS/RS-FEC na Samsung 14 nm i 22FDX; površina i snaga", "~0,5 h", "čekanje 2–4 ned."],
            ["80", "K1-link na V80: QSFP56 i tvrdi Ethernet MAC kartice, dva V80 i obična 100G NIC kao drugi kraj (zamenjuje „sirovi QSFP“ iz 37a)", "~2 h", "~2 ned., par V80 + NIC"],
            ["81", "Veće od Quad-a: pravi tragovi eksperata (Q-023), veći modeli, svič; odluka o 4. portu ili B2 za proizvod", "~1,5 h", "posle 79"]]
    s.append(T(rows, [0.9, 11.0, 1.6, 3.5], ["l", "l", "r", "l"], fs=7.0))
    s.append(P("Tabela 5. Novi zadaci u isa/TASKS.md (sledeći slobodan broj bio je 77). Agent = sati rada agenta (procena, kao u "
               "ostalim zadacima); realno trajanje je ~0,3× tog broja po dosadašnjem tempu.", cap))
    s += B(["<b>Test čip (14 nm MPW):</b> jedan port x8, K1-link, oba načina okvira; Ethernet način bez obaveznog FEC-a za kratke "
            "veze, sa RS-FEC-om za kabl. Glavna korist: priključak na običan 100G NIC i svič od prvog dana.",
            "<b>Proizvod (Duo / Quad):</b> tri porta, sirov 32G unutar kartice (najviše GB/s), Ethernet na konektorima. "
            "Ako ponuda (79) potvrdi PAM4 na 14 nm po razumnoj površini, razmotriti B2 za spoljne portove.",
            "<b>Druga generacija:</b> ako kupci traže velike klastere preko DC svičeva, tada UEC ili SUE-T / ESUN umesto sopstvenog "
            "ponavljanja od kraja do kraja.",
            f"<b>Ukupno vreme:</b> agent ~6,5 h za 78–81 (realno ~2 h); tim: +4 nedelje RTL-a i +3 nedelje softvera u odnosu na "
            f"37a (12 + 10), bez licence ako se RS-FEC napiše sam (+8–10 nedelja) ili 0,2–0,6 M USD licence."])

    # ---------------------------------------------------------------- A izvori
    s += SEC("A", "Izvori (provereno 12. decembra 2026)", need=70 * mm)
    rows = [["Činjenica", "Izvor"],
            ["Wormhole: 16 Ethernet jezgara po 100 Gb/s, paket 16–1500 B, ~50 B zaglavlja, ~500–650 ns po skoku, Galaxy 4×8",
             "github.com/tenstorrent/tt-metal, tech_reports/EthernetMultichip/BasicEthernetGuide.md"],
            ["TT-link (16 B zaglavlje, Go-Back-N), „compliance“ način, TT-Fabric, ravni rutiranja (WH 4, BH 2 po smeru), BH 2 RISC-V",
             "tt-metal, tech_reports/TT-Fabric/TT-Fabric-Architecture.md"],
            ["Blackhole: 14 Ethernet jezgara", "tt-metal, tech_reports/Blackhole/BlackholeBringUpProgrammingGuide.md"],
            ["Blackhole: 10 linkova po 400 Gb/s; Galaxy 32 čipa 4×8", "The Register, 27. avg 2024 (Hot Chips)"],
            ["Galaxy Blackhole: 14 QSFP-DD 800G po fioci, 2D torus, bez sviča, 2× 200G za korisnike", "docs.tenstorrent.com, galaxy-blackhole.pdf"],
            ["Galaxy Blackhole GA, 32 čipa, ~110 hilj. USD", "The Register, 28. apr 2026"],
            ["Wormhole n300: dva čipa spojena Ethernet-om (E8/E9 ↔ E0/E1), QSFP-DD", "corsix.org, „Tenstorrent Wormhole Series Part 4“"],
            ["Broadcom Tomahawk Ultra: 250 ns, zaglavlje 46 → 10 B, LLR, CBFC", "techzine.eu, 15. jul 2025"],
            ["ESUN (OCP, okt 2025) i SUE-T", "broadcom.com, „Introducing Ethernet Scale-Up Networking“"],
            ["Alveo V80: četiri QSFP56 porta", "docs.amd.com DS1013"]]
    s.append(T(rows, [9.0, 8.0], fs=6.9))

    s += SEC("B", "Pretpostavke (PROCENA)", need=70 * mm)
    rows = [["Stavka", "A", "B1", "B2", "C"]]
    def row(lbl, f):
        rows.append([lbl] + [f(M.OPT[k]) for k in ("A", "B1", "B2", "C")])
    row("SerDes mm² po liniji, 14 / 22 nm", lambda o: f"{c(o['mm2_lane'][14])} / {c(o['mm2_lane'][22])}")
    row("Kontroler (+MAC/PCS/FEC) mm² po portu x8, 14 / 22", lambda o: f"{c(o['mm2_ctrl_port'][14])} / {c(o['mm2_ctrl_port'][22])}")
    row("pJ/bit (SerDes + logika)", lambda o: c(o["pj_bit"]))
    row("W po upaljenoj liniji bez saobraćaja", lambda o: c(o["w_idle_lane"]))
    row("Skok, ns", lambda o: f"{o['hop_ns'][0]}–{o['hop_ns'][1]}")
    row("Licenca IP iznad SerDes-a, M USD", lambda o: f"{c(o['ip_musd'][0])}–{c(o['ip_musd'][1])}")
    s.append(T(rows, [6.2, 2.7, 2.7, 2.7, 2.7], ["l", "r", "r", "r", "r"], fs=6.9))
    s.append(P("Sve vrednosti u tabeli B su procene prvog reda i treba ih zameniti ponudom dobavljača (task 79). Ethernet okvir: "
               "2 KB korisnog tereta, 54 B zaglavlja (K1-link 16, MAC 14, FCS 4, preambula 8, razmak 12). Svič dodaje 250 ns "
               "(600 ns za RoCE). Pokretanje: <font name='In'>python3 step7/eth_c2c.py</font>, zatim ova skripta.", SW.small))
    doc.build(s)


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "CRYODYNE_K1_Ethernet_C2C.pdf"))
