"""PDF: CRYODYNE K1-22rD-48 — skup instrukcija Xcry 0.2 (SWISS stil).

Tekst se uzima iz ISA dokumenta (doc.xml, izvezen iz Claude Docs), nacrti se crtaju u drawings.py,
a vremenski tokovi dolaze iz simulatora xcrysim (isti primeri kao u repozitoriju).
"""
import os
import re
import sys
import io
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "examples"))

from reportlab.platypus import (Paragraph, Spacer, PageBreak, CondPageBreak, KeepTogether, Table, TableStyle,
                                XPreformatted, Image, NextPageTemplate, PageTemplate, Frame)
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm, cm
from reportlab.lib.colors import white
import swiss as SW
from swiss import P, S, T, SEC, Rule, Figures, RED, INK, G1, G2, G3, G4, G5, REDL, body, small, cell, cellh
import drawings as D

import run_examples as RE

# ----------------------------------------------------------------- stilovi
h3 = S("h3x", font="InS", size=10, lead=13, spaceBefore=6, spaceAfter=3)
mono = ParagraphStyle("mono", fontName="Mono", fontSize=6.7, leading=8.6, textColor=INK)
bul = S("bulx", leftIndent=11, bulletIndent=0, spaceAfter=3)
chk_done = S("chkd", leftIndent=11, bulletIndent=0, spaceAfter=3, bulletFontName="DV", bulletColor=RED)
chk_open = S("chko", leftIndent=11, bulletIndent=0, spaceAfter=3, bulletFontName="DV")
num = S("numx", leftIndent=13, bulletIndent=0, spaceAfter=3)
GREEK = set("αβσΣ")


def fix_chars(s):
    s = s.replace("ᵀ", "<super>T</super>")
    s = s.replace("⁻⁷", "<super>−7</super>").replace("⁻⁴", "<super>−4</super>")
    return "".join(f"<font name='DV'>{ch}</font>" if ch in GREEK else ch for ch in s)


def inline(el):
    """XML pasus -> reportlab markup."""
    out = []
    for t in el:
        if t.tag == "text":
            txt = escape(t.text or "")
            for ch in t:
                inner = escape("".join(ch.itertext()))
                if ch.tag == "bold":
                    txt += f"<b>{inner}</b>"
                elif ch.tag == "code":
                    txt += f"<font name='Mono' size='-0.8'>{inner}</font>"
                elif ch.tag == "link":
                    href = ch.attrib.get("href", "https://github.com/urosn/cryodyne-arch/tree/main/isa")
                    txt += f"<a href='{href}' color='#E2231A'>{inner}</a>"
                else:
                    txt += inner
                txt += escape(ch.tail or "")
            out.append(txt)
        elif t.tag in ("bold",):
            out.append(f"<b>{escape(''.join(t.itertext()))}</b>")
    return fix_chars("".join(out))


def codeblock(text):
    t = XPreformatted(escape(text), mono)
    tb = Table([[t]], colWidths=[None], hAlign="LEFT")
    tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), G5), ("LEFTPADDING", (0, 0), (-1, -1), 6),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 5),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("LINEBEFORE", (0, 0), (0, -1), 1.2, RED)]))
    tb.spaceAfter = 7
    return tb


def latex_img(src):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    expr = "$" + src.replace("\\left(", "(").replace("\\right)", ")").replace("^{\\top}", "^{T}") + "$"
    fig = plt.figure(figsize=(0.01, 0.01))
    fig.text(0, 0, expr, fontsize=13, color="#111111")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=300, bbox_inches="tight", pad_inches=0.04, transparent=True)
    plt.close(fig)
    buf.seek(0)
    from reportlab.lib.utils import ImageReader
    ir = ImageReader(buf)
    w, h = ir.getSize()
    buf.seek(0)
    im = Image(buf, width=w * 72 / 300, height=h * 72 / 300)
    im.hAlign = "LEFT"
    return [Spacer(1, 2), im, Spacer(1, 6)]


def table(el, cw_total):
    rows = []
    for r in el.findall("row"):
        rows.append([inline(c.find("paragraph")) if c.find("paragraph") is not None else "" for c in r.findall("cell")])
    n = len(rows[0])
    lens = [max(len(re.sub("<[^>]+>", "", r[i])) for r in rows) for i in range(n)]
    lens = [min(max(l, 6), 60) for l in lens]
    tot = sum(lens)
    widths = [cw_total * l / tot / cm for l in lens]
    if re.sub("<[^>]+>", "", rows[0][0]).strip() == "#":
        widths[0] = 0.6
        rest = cw_total / cm - 0.6
        s2 = sum(lens[1:])
        widths[1:] = [rest * l / s2 for l in lens[1:]]
    fs = 7.4 if n <= 3 else (7.0 if n == 4 else 6.5)
    align = ["l"] * n
    return T(rows, widths, align, fs=fs)


# ----------------------------------------------------------------- simulacije za nacrte
def traces():
    return RE.ex_matmul(), RE.ex_attention(), RE.ex_moe(), RE.ex_gdn()


def mx_col(op):
    return RED if op.endswith(".MM") else (INK if op.endswith(".ST") else G2)


def figs(cw):
    mm_, at, moe, gdn = traces()
    F = {}
    F["chip"] = D.ChipTile(("Slika 1.", "Čip od 24 polja i sastav jednog polja. Jezgro samo izdaje naloge; računaju jedinice."))
    F["life"] = D.Lifecycle(("Slika 2.", "Tok jednog naloga: DMA javlja sem1, MX0.MM ga čeka u svom redu, a jezgro ide dalje."))
    F["sys"] = D.Systolic(("Slika 6.", "Sistolički niz: aktivacije teku sleva, zbirovi naniže u akumulator; senka se puni uporedo."))
    F["fp4"] = D.FP4Block(("Slika 3.", "Četvorobitni formati: elementi E2M1 i zajednička skala bloka."))
    F["desc"] = D.BitFields([("Deskriptor tenzora", [("rez.", 8, False), ("scaleoff", 16, False), ("layout", 4, False),
                                                     ("dt", 4, True), ("stride", 24, False), ("cols", 16, False),
                                                     ("rows", 16, False), ("base (40 bita)", 40, True)])], 128,
                            ("Slika 4.", "Deskriptor tenzora: 128 bita; jedinica ga kopira kada nalog bude izdat."))
    F["fmt"] = D.BitFields([("Format A (asinhroni)", [("op", 3, True), ("w", 4, True), ("rs2", 5, False), ("rs1", 5, False),
                                                      ("funct3", 3, False), ("s", 5, True), ("opcode", 7, False)]),
                            ("Format R (sinhroni)", [("funct7", 7, False), ("rs2", 5, False), ("rs1", 5, False),
                                                     ("funct3", 3, False), ("rd", 5, False), ("opcode", 7, False)]),
                            ("Format I (konstanta)", [("sub", 4, False), ("arg", 8, False), ("rs1", 5, False),
                                                      ("funct3", 3, False), ("rd", 5, False), ("opcode", 7, False)])], 32,
                           ("Slika 5.", "Tri formata instrukcija; crveno su polja koja format A dodaje: operacija, semafor koji čeka i semafor koji javlja."),
                           h=58)
    F["amap"] = D.AddressMap(("Slika 7.", "Adresni prostor: jezgro pristupa samo lokalnom SRAM-u, ostalom samo DMA."))
    F["kv"] = D.PagedKV(("Slika 8.", "KV keš po stranicama: tabela pomeraja vodi DMA.GATHER do rasutih stranica."))
    F["host"] = D.HostRing(("Slika 9.", "Komandni red domaćina: jedan upis u zvono pokreće čitanje celog niza komandi."))
    lanes_mm = [("DMA", lambda t, u, o: u == "DMA", G2),
                ("MX0 · težine", lambda t, u, o: o.endswith(".LDW"), INK),
                ("MX0 · računanje", lambda t, u, o: u == "MX0" and o.endswith((".MM", ".ST")), mx_col)]
    F["tl_mm"] = D.Timeline(mm_["chip"].log, lanes_mm, mm_["cycles"],
                            ("Slika 10.", f"Primer 9.1 u simulatoru: {nth(mm_['cycles'])} taktova. Crveno MX0.MM, crno upis (MX0.ST); učitavanje težina se preklapa sa računanjem."),
                            title="Vremenski tok primera 9.1 (iz simulatora)")
    lanes_at = [("DMA (gather)", lambda t, u, o: u == "DMA", G2),
                ("MX0 · težine", lambda t, u, o: o.endswith(".LDW"), INK),
                ("MX0 · računanje", lambda t, u, o: u == "MX0" and o.endswith((".MM", ".ST")), mx_col)]
    F["tl_at"] = D.Timeline(at["chip"].log, lanes_at, at["cycles"],
                            ("Slika 11.", f"Primer 9.2: {nth(at['cycles'])} taktova; niz je zauzet kratko, a praznine su rad VPU nad softmax-om."),
                            title="Vremenski tok primera 9.2 (iz simulatora)")
    lanes_moe = [(f"Polje {k} · {nm}", (lambda kk, uu: (lambda t, u, o: t == kk and u == uu))(k, u), col)
                 for k in range(3) for nm, u, col in (("DMA/NoC", "DMA", G2), ("MX0", "MX0", RED))]
    F["tl_moe"] = D.Timeline(moe["chip"].log, lanes_moe, moe["cycles"],
                             ("Slika 13.", f"Primer 9.4: {nth(moe['cycles'])} taktova na tri polja."), title="Vremenski tok primera 9.4 (iz simulatora)")
    F["moe"] = D.MoEFlow(("Slika 12.", "MoE na tri polja: putuju tokeni, a težine eksperata ostaju u svojim poljima."))
    return F, (mm_, at, moe, gdn)


# ----------------------------------------------------------------- telo dokumenta iz XML-a
PLACE_AFTER = {  # (tekst na pocetku bloka) -> nacrt
    "D-48 je mreža od 24": "chip",
    "Kako teče jedan nalog": "life",
    "Sistolički niz množi u FP8": None,
    "Blok-skaliranje": "fp4",
    "Primer: blok težina od 64": "desc",
    "U jednoj klasi sve instrukcije": "fmt",
    "Asinhrone; svaka postoji dva puta": "sys",
    "Jezgro sme da čita i piše samo lokalni": "amap",
    "KV keš po stranicama": "kv",
    "Domaćin ne upravlja poljima": "host",
    "Iskorišćenje je 53": "tl_mm",
    "Rezultat je isti kao kod reference": "tl_at",
    "Težine eksperata nijednom": "moe_both",
}
SKIP_CODE_STARTS = (" 31  29 28",)   # ASCII crtez formata A zamenjen je slikom 6


def body_flow(F, cw):
    root = ET.parse(os.path.join(HERE, "isa_doc_v0.2.xml")).getroot()
    out = []
    for el in root:
        tag = el.tag
        if tag == "paragraph":
            hd = el.attrib.get("heading")
            if el.find("date") is not None or el.find("mention") is not None:
                continue
            txt = inline(el)
            plain = re.sub("<[^>]+>", "", txt)
            if hd == "1":
                continue
            if hd == "2":
                m = re.match(r"(\d+)\.\s*(.*)", plain)
                numtxt, title = (m.group(1), m.group(2)) if m else ("", plain)
                out += SEC(numtxt.zfill(2), title, need=60 * mm)
                continue
            if hd == "3":
                out.append(CondPageBreak(35 * mm))
                out.append(P(txt, h3))
                continue
            out.append(P(txt, body))
            for k, v in PLACE_AFTER.items():
                if plain.startswith(k) and v:
                    if v == "moe_both":
                        out += [Spacer(1, 3), F["moe"], Spacer(1, 4), F["tl_moe"], Spacer(1, 6)]
                    else:
                        out += [Spacer(1, 3), F[v], Spacer(1, 6)]
        elif tag == "list":
            kind = el.attrib.get("kind")
            for i, li in enumerate(el.findall("listItem")):
                p = li.find("paragraph")
                txt = inline(p)
                if kind == "ordered":
                    out.append(Paragraph(txt, num, bulletText=f"{i + 1}."))
                elif kind == "check":
                    done = li.attrib.get("checked") == "true"
                    out.append(Paragraph(txt, chk_done if done else chk_open, bulletText="■" if done else "□"))
                else:
                    out.append(Paragraph(txt, bul, bulletText="—"))
            out.append(Spacer(1, 3))
        elif tag == "table":
            out.append(table(el, cw))
        elif tag == "codeBlock":
            text = "".join(el.itertext())
            if el.attrib.get("language") == "latex":
                out += latex_img(text)
            elif text.startswith(SKIP_CODE_STARTS):
                continue
            else:
                out.append(codeblock(text))
        elif tag == "embed":
            continue
    return out


# ----------------------------------------------------------------- naslovna strana i uvod
def n1(x):
    return f"{x:.1f}".replace(".", ",")


def nth(x):
    return f"{x:,}".replace(",", ".")


def cover(cw, res):
    mm_, at, moe, gdn = res
    s = []
    s.append(Spacer(1, 30 * mm))
    s.append(Rule(space=(0, 10)))
    s.append(P("Xcry", S("cv1", font="InD", size=64, lead=66, color=RED)))
    s.append(P("Skup instrukcija čipa K1-22rD-48", S("cv2", font="InD", size=26, lead=31)))
    s.append(P("Arhitektura, kodiranje, memorijski model, primeri i simulator", S("cv3", font="InDM", size=13.5, lead=18, color=G1, spaceAfter=18)))
    s.append(Figures([("46", "instrukcija u\nosam grupa"), ("4 / 4", "primera prolazi\nu simulatoru"),
                      ("22", "testa u\nrepozitorijumu"), ("354", "TFLOPS u FP8,\n48 nizova 64×64")], accent=(0,), size=28))
    s.append(Spacer(1, 26 * mm))
    meta = [["Dokument", "Nacrt 0.2 · 9. decembar 2026"],
            ["Čip", "K1-22rD-48 (kratko D-48): porodica K1, 22 nm, revizija D, 48 sistoličkih nizova"],
            ["Izvor istine", "isa/xcry.yaml u repozitorijumu github.com/urosn/cryodyne-arch"],
            ["Simulator", "isa/xcrysim · primeri isa/examples · testovi isa/tests"],
            ["Status", "Predlog arhitekture. Kodovi i latencije su proveravani simulatorom, a ne u RTL-u ni na silicijumu."]]
    s.append(T([["", ""]] + meta, [3.2, cw / cm - 3.2], header=False))
    s.append(PageBreak())
    # sazetak
    s += SEC("00", "Sažetak", need=80 * mm)
    s.append(P("Xcry je proširenje skupa instrukcija RISC-V kojim malo jezgro u svakom od 24 polja čipa upravlja "
               "sistoličkim nizovima, vektorskom jedinicom, jedinicom stanja i prenosom podataka. Jezgro ne računa "
               "matrice; ono izdaje naloge jedinicama i drži redosled, a jedinice rade uporedo. Svaki nalog nosi broj "
               "semafora na koji čeka i broj semafora koji javlja kad završi. Tako kompajler izražava zavisnosti, "
               "a jezgro ne mora da stoji.", SW.lead))
    s.append(P("Ova verzija nije samo dokument. Sve instrukcije su opisane u jednom fajlu, iz kog se prave asembler i "
               "simulator. Četiri primera iz dokumenta rade u simulatoru i daju isti rezultat kao NumPy. Greška koju je "
               "imao nacrt 0.1 hvata se automatski.", body))
    rows = [["Primer", "Taktova", "µs pri 0,9 GHz", "Iskorišćenje niza", "Rezultat"],
            ["9.1 množenje matrica 256×256·256×128", nth(mm_['cycles']), n1(mm_['cycles'] / 900), f"{mm_['mx_util'] * 100:.0f} %", "isto kao NumPy"],
            ["9.2 korak atencije, kontekst 256", nth(at['cycles']), n1(at['cycles'] / 900), f"{at['mx_util'] * 100:.0f} %",
             "isto kao referenca; " + n1(at['err_exact'] * 100) + " % prema tačnoj"],
            ["9.3 Gated DeltaNet, 16 tokena", nth(gdn['cycles']), n1(gdn['cycles'] / 900), "–", "izlaz 1,2·10<super>−7</super>; stanje u FP16 2,5·10<super>−4</super>"],
            ["9.4 MoE na tri polja", nth(moe['cycles']), n1(moe['cycles'] / 900), "–", "isto kao NumPy"]]
    s.append(T(rows, [6.4, 1.8, 2.3, 2.6, cw / cm - 13.1], ["l", "r", "r", "r", "l"]))
    s.append(P("<b>Šta je simulator pokazao.</b> Atencija pri dekodiranju jednog agenta koristi niz oko 1 % vremena, "
               "jer jedan agent daje samo 8 redova; čip se isplati tek kada u istom nalogu obrađuje mnogo agenata. "
               "Jedinica stanja od 64 elementa po taktu je usko grlo za Gated DeltaNet: oko 1.070 taktova po tokenu "
               "i glavi. Oba nalaza ulaze u otvorena pitanja (odeljak 10).", body))
    s.append(P("<b>Kako čitati.</b> Odeljci 1–5 opisuju model čipa i kodiranje, 6 je referenca instrukcija, 7–8 memoriju i vezu "
               "sa domaćinom, 9 primere, 10–11 otvorena pitanja i sve odluke sa obrazloženjem, 12 simulator, 13 rečnik "
               "imena. Uz svaku tvrdnju o brzini stoji da li je provereno modelom ili simulatorom, ili je procena.", small))
    s.append(PageBreak())
    return s


def main(out):
    doc = SW.Doc(out, "K1-22rD-48 · Xcry", "Skup instrukcija, nacrt 0.2", date="9. decembar 2026",
                 version="Nacrt 0.2", conf="Poverljivo")
    cw = doc.cw
    F, res = figs(cw)
    story = cover(cw, res) + body_flow(F, cw)
    doc.build(story)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "CRYODYNE_K1-22rD-48_Xcry_ISA_v0.2.pdf"))
