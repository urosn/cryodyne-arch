import sys
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter as CL
from data import *

H = {
 "param": T("Parametar","Parameter","Параметр"), "val": T("Vrednost","Value","Значение"),
 "unit": T("Jedinica","Unit","Ед."), "st": T("Status","Status","Статус"),
 "note": T("Napomena","Note","Примечание"), "item": T("Stavka","Item","Позиция"),
 "qty": T("Kol.","Qty","Кол."), "uprice": T("Jed. cena (USD)","Unit price (USD)","Цена ед. (USD)"),
 "tot": T("Ukupno (USD)","Total (USD)","Итого (USD)"),
 "id": T("ID","ID","ID"), "cat": T("Kategorija","Category","Категория"), "ph": T("Faza","Phase","Фаза"),
 "umin": T("Jed. min","Unit min","Ед. мин."), "umax": T("Jed. max","Unit max","Ед. макс."),
 "tmin": T("Ukupno min","Total min","Итого мин."), "tmax": T("Ukupno max","Total max","Итого макс."),
 "kind": T("Vrsta troška","Cost type","Тип затрат"), "src": T("Dobavljač ili izvor","Vendor or source","Поставщик или источник"),
 "prio": T("Prioritet","Priority","Приоритет"), "topic": T("Tema","Topic","Тема"), "where": T("Gde","Where","Где"),
 "now": T("Sada piše","Currently says","Сейчас написано"), "should": T("Treba da piše","Should say","Должно быть"),
 "why": T("Zašto / izvor","Why / source","Почему / источник"),
 "dev": T("Uređaj","Device","Устройство"), "price": T("Cena (USD)","Price (USD)","Цена (USD)"),
 "pst": T("Izvor cene","Price source","Источник цены"),
 "a8": T("Agenti, 8k kontekst","Agents, 8k context","Агенты, контекст 8k"),
 "a64": T("Agenti, 64k kontekst","Agents, 64k context","Агенты, контекст 64k"),
 "at": T("Agenti, alati (mešano)","Agents, tool use (mixed)","Агенты, инструменты (смеш.)"),
 "pw": T("Snaga (W)","Power (W)","Мощность (Вт)"),
 "a8d": T("Agenti 8k na 1.000 USD","Agents 8k per USD 1,000","Агенты 8k на 1000 USD"),
 "months": T("Meseci","Months","Месяцы"),
}
L = {
 "bom": T("BOM ukupno","BOM total","BOM итого"),
 "mk": T("Prodajna cena (BOM × marža, zaokruženo na 100)","Sale price (BOM × markup, rounded to 100)","Цена продажи (BOM × наценка, округл. до 100)"),
 "memsh": T("Udeo memorije u BOM-u","Memory share of BOM","Доля памяти в BOM"),
 "amcost": T("Trošak sa amortizacijom maski i IP-a","Cost incl. mask and IP amortisation","Затраты с амортизацией масок и IP"),
 "gm": T("Bruto marža posle amortizacije","Gross margin after amortisation","Валовая маржа после амортизации"),
 "gross": T("Čipova po pločici (bruto)","Dies per wafer (gross)","Кристаллов на пластину (брутто)"),
 "yield": T("Prinos (Poasonov model)","Yield (Poisson model)","Выход годных (модель Пуассона)"),
 "good": T("Dobrih čipova po pločici","Good dies per wafer","Годных кристаллов на пластину"),
 "die": T("Cena silicijuma po čipu","Silicon cost per die","Стоимость кремния на кристалл"),
 "pkg": T("Čip u kućištu, testiran (bez amortizacije)","Packaged, tested chip (no amortisation)","Чип в корпусе, протестирован (без амортизации)"),
 "am": T("Amortizacija maski i IP-a po čipu","Mask and IP amortisation per chip","Амортизация масок и IP на чип"),
 "pkgam": T("Čip sa amortizacijom","Chip incl. amortisation","Чип с амортизацией"),
 "total": T("UKUPNO","TOTAL","ИТОГО"),
 "cum": T("Kumulativno","Cumulative","Нарастающим итогом"),
 "summin": T("Minimum po fazi i kategoriji (USD)","Minimum by phase and category (USD)","Минимум по фазам и категориям (USD)"),
 "summax": T("Maksimum po fazi i kategoriji (USD)","Maximum by phase and category (USD)","Максимум по фазам и категориям (USD)"),
 "nosal": T("Plate, prostor, putovanja i rezerva NISU uključeni; ovo je samo nabavka (oprema, licence, usluge, proizvodnja).",
            "Salaries, premises, travel and contingency are NOT included; this is procurement only (equipment, licences, services, manufacturing).",
            "Зарплаты, помещение, командировки и резерв НЕ включены; только закупки (оборудование, лицензии, услуги, производство)."),
 "legend": T("Status: provereno = cena nađena u izvoru 2026; delimično = izvor postoji, ali ne za tačno ovu stavku; procena = moja procena, zameniti ponudom.",
             "Status: verified = price found in a 2026 source; partly = a source exists but not for exactly this item; estimate = my estimate, replace with a quote.",
             "Статус: проверено = цена найдена в источнике 2026 г.; частично = источник есть, но не точно для этой позиции; оценка = моя оценка, заменить предложением."),
 "ovkey": T("Ključni brojevi","Key figures","Ключевые показатели"),
 "cmp": T("Poređenje sa konkurencijom (broj agenata pri p95 kruga < 10 s, model iz koraka 7)","Comparison with competitors (agents at p95 turn < 10 s, step 7 model)","Сравнение с конкурентами (агенты при p95 цикла < 10 с, модель шага 7)"),
 "cmpn": T("Brojevi agenata su iz simulatora (procena), ne merenje. Cena kartice ne uključuje računar domaćin.",
           "Agent counts come from the simulator (estimate), not measurement. Card prices exclude the host computer.",
           "Числа агентов из симулятора (оценка), не измерение. Цена карты без хост-компьютера."),
 "procph": T("Nabavka po fazi (USD)","Procurement by phase (USD)","Закупки по фазам (USD)"),
 "series": T("Prva serija: 1.000 Duo kartica (po BOM-u)","First run: 1,000 Duo cards (at BOM)","Первая партия: 1000 карт Duo (по BOM)"),
 "seriesn": T("Obrtni kapital; vraća se prodajom. Memoriju treba ugovoriti unapred.","Working capital; recovered through sales. Memory must be contracted in advance.","Оборотный капитал; возвращается продажами. Память нужно законтрактовать заранее."),
}

thin = Side(style="thin", color="BFBFBF")
BRD = Border(bottom=thin)
HFILL = PatternFill("solid", fgColor="1F3A5F")
HFONT = Font(bold=True, color="FFFFFF")
TFONT = Font(bold=True, size=14)
BOLD = Font(bold=True)
INFILL = PatternFill("solid", fgColor="FFF2CC")  # ulazne vrednosti
USD = '#,##0'
WRAP = Alignment(wrap_text=True, vertical="top")

def q(name): return "'" + name + "'"

def header(ws, row, cols, lg):
    for i, k in enumerate(cols, 1):
        c = ws.cell(row=row, column=i, value=H[k][lg] if k in H else k)
        c.fill = HFILL; c.font = HFONT; c.alignment = Alignment(wrap_text=True, vertical="center")

def widths(ws, w):
    for i, x in enumerate(w, 1): ws.column_dimensions[CL(i)].width = x

def build(lg):
    wb = Workbook()
    names = {k: v[lg] for k, v in SHEETS.items()}
    wss = {}
    first = True
    for k in ["ov","pr","ps","fx","duo","quad","chip","as"]:
        if first:
            ws = wb.active; ws.title = names[k]; first = False
        else:
            ws = wb.create_sheet(names[k])
        wss[k] = ws

    # ---------------- Pretpostavke
    ws = wss["as"]; A = {}
    ws["A1"] = SHEETS["as"][lg]; ws["A1"].font = TFONT
    header(ws, 3, ["param","val","unit","st","note"], lg)
    for i, (key, p, v, u, st, n) in enumerate(ASSUME, 4):
        ws.cell(row=i, column=1, value=p[lg])
        c = ws.cell(row=i, column=2, value=v); c.fill = INFILL
        if isinstance(v, (int,)) and v >= 1000: c.number_format = USD
        ws.cell(row=i, column=3, value=u if isinstance(u, str) else u[lg])
        ws.cell(row=i, column=4, value=ST[st][lg])
        ws.cell(row=i, column=5, value=n if isinstance(n, str) else n[lg]).alignment = WRAP
        A[key] = f"{q(names['as'])}!$B${i}"
    widths(ws, [40, 14, 10, 18, 80])

    # ---------------- Cena cipa
    ws = wss["chip"]
    ws["A1"] = SHEETS["chip"][lg] + " — D-48, 22 nm"; ws["A1"].font = TFONT
    header(ws, 3, ["param","val","note"], lg)
    rows = [
     (SHEETS["as"][lg] + ": " + ASSUME[2][1][lg], f"={A['area']}", "mm²"),
     (L["gross"][lg], f"=PI()*({A['wd']}/2)^2/{A['area']}-PI()*{A['wd']}/SQRT(2*{A['area']})", ""),
     (L["yield"][lg], f"=EXP(-{A['area']}/100*{A['d0']})", "Y = e^(−A·D0)"),
     (L["good"][lg], "=B5*B6", ""),
     (L["die"][lg], f"={A['wafer']}/B7", "USD"),
     (ASSUME[9][1][lg], f"={A['sub']}", "USD"),
     (ASSUME[10][1][lg], f"={A['asm']}", "USD"),
     (ASSUME[11][1][lg], f"={A['ate']}", "USD"),
     (ASSUME[12][1][lg], f"={A['oth']}", "USD"),
     (L["pkg"][lg], "=SUM(B8:B12)", "USD"),
     (L["am"][lg], f"=({A['masks']}+{A['iplic']})/{A['vol']}", "USD"),
     (L["pkgam"][lg], "=B13+B14", "USD"),
    ]
    for i, (a, f, n) in enumerate(rows, 4):
        ws.cell(row=i, column=1, value=a); c = ws.cell(row=i, column=2, value=f)
        c.number_format = "0.0%" if i == 6 else ("#,##0.0" if i in (5,7,8) else USD)
        ws.cell(row=i, column=3, value=n)
    for r in (13, 15):
        ws.cell(row=r, column=1).font = BOLD; ws.cell(row=r, column=2).font = BOLD
    CHIP = f"{q(names['chip'])}!$B$13"; AMORT = f"{q(names['chip'])}!$B$14"
    widths(ws, [52, 14, 30])

    # ---------------- BOM
    def bom(ws, title, items, nchips):
        ws["A1"] = title; ws["A1"].font = TFONT
        header(ws, 3, ["item","qty","uprice","tot","st","note"], lg)
        r = 4; memrows = []
        for (it, qty, up, st, n) in items:
            ws.cell(row=r, column=1, value=it[lg])
            ws.cell(row=r, column=2, value=qty)
            if up == "chip": u = f"={CHIP}"
            elif up == "mem": u = f"={A['pkgmem']}"; memrows.append(r)
            else: u = up
            c = ws.cell(row=r, column=3, value=u); c.number_format = USD
            if not isinstance(u, str): c.fill = INFILL
            c = ws.cell(row=r, column=4, value=f"=B{r}*C{r}"); c.number_format = USD
            ws.cell(row=r, column=5, value=ST[st][lg])
            ws.cell(row=r, column=6, value=n if isinstance(n, str) else n[lg]).alignment = WRAP
            r += 1
        last = r - 1; r += 1
        tot = r
        ws.cell(row=r, column=1, value=L["bom"][lg]).font = BOLD
        c = ws.cell(row=r, column=4, value=f"=SUM(D4:D{last})"); c.number_format = USD; c.font = BOLD
        r += 1
        ws.cell(row=r, column=1, value=L["memsh"][lg])
        c = ws.cell(row=r, column=4, value="=(" + "+".join(f"D{m}" for m in memrows) + f")/D{tot}"); c.number_format = "0%"
        r += 1; price = r
        ws.cell(row=r, column=1, value=L["mk"][lg]).font = BOLD
        c = ws.cell(row=r, column=4, value=f"=CEILING(D{tot}*{A['mk']},100)"); c.number_format = USD; c.font = BOLD
        r += 1
        ws.cell(row=r, column=1, value=L["amcost"][lg])
        c = ws.cell(row=r, column=4, value=f"=D{tot}+{nchips}*{AMORT}"); c.number_format = USD
        r += 1
        ws.cell(row=r, column=1, value=L["gm"][lg])
        c = ws.cell(row=r, column=4, value=f"=(D{price}-D{r-1})/D{price}"); c.number_format = "0%"
        widths(ws, [52, 8, 16, 16, 20, 60])
        return tot, price
    dt, dp = bom(wss["duo"], SHEETS["duo"][lg] + " — 2× D-48, 128 GB", BOM_DUO, 2)
    qt, qp = bom(wss["quad"], SHEETS["quad"][lg] + " — 4× D-48, 256 GB", BOM_QUAD, 4)
    DUOB = f"{q(names['duo'])}!$D${dt}"; DUOP = f"{q(names['duo'])}!$D${dp}"
    QB = f"{q(names['quad'])}!$D${qt}"; QP = f"{q(names['quad'])}!$D${qp}"

    # ---------------- Nabavka
    ws = wss["pr"]
    ws["A1"] = SHEETS["pr"][lg] + " — " + T("od pre-seed faze do prve serije","from pre-seed to first production run","от pre-seed до первой серии")[lg]; ws["A1"].font = TFONT
    ws["A2"] = L["legend"][lg]
    cols = ["id","cat","item","ph","qty","umin","umax","tmin","tmax","kind","st","src","note"]
    header(ws, 3, cols, lg)
    items = list(PROC) + [("HW-08","hw",L["series"],"b",1000,"duo","duo","unit","calc","",L["seriesn"])]
    r = 4
    for (iid, cat, it, ph, qty, mn, mx, kind, st, src, n) in items:
        vals = [iid, CAT[cat][lg], it[lg], PH[ph][lg], qty,
                f"={DUOB}" if mn == "duo" else mn, f"={DUOB}" if mx == "duo" else mx,
                f"=E{r}*F{r}", f"=E{r}*G{r}", KIND[kind][lg], ST[st][lg],
                src if isinstance(src, str) else src[lg], n if isinstance(n, str) else n[lg]]
        for j, v in enumerate(vals, 1):
            c = ws.cell(row=r, column=j, value=v)
            if j in (6,7,8,9): c.number_format = USD
            if j in (6,7) and not isinstance(v, str): c.fill = INFILL
            if j in (3,13): c.alignment = WRAP
        r += 1
    plast = r - 1
    ws.cell(row=r+1, column=3, value=L["total"][lg]).font = BOLD
    for col in ("H","I"):
        c = ws[f"{col}{r+1}"]; c.value = f"=SUM({col}4:{col}{plast})"; c.number_format = USD; c.font = BOLD
    ws.freeze_panes = "D4"
    widths(ws, [8, 22, 46, 11, 7, 12, 12, 13, 13, 18, 16, 28, 60])
    PR = q(names["pr"])

    # ---------------- Sazetak nabavke
    ws = wss["ps"]
    ws["A1"] = SHEETS["ps"][lg]; ws["A1"].font = TFONT
    ws["A2"] = L["nosal"][lg]; ws["A2"].font = Font(italic=True, color="C00000")
    blocks = {}
    r = 4
    for bk, col in (("summin","H"), ("summax","I")):
        ws.cell(row=r, column=1, value=L[bk][lg]).font = BOLD
        r += 1
        hdr = [H["cat"][lg]] + [f"{PH[p][lg]} ({PH_MONTHS[p]})" for p in PH_ORDER] + [L["total"][lg]]
        for j, v in enumerate(hdr, 1):
            c = ws.cell(row=r, column=j, value=v); c.fill = HFILL; c.font = HFONT; c.alignment = Alignment(wrap_text=True)
        r += 1; top = r
        for cat in CAT_ORDER:
            ws.cell(row=r, column=1, value=CAT[cat][lg])
            for j, p in enumerate(PH_ORDER, 2):
                c = ws.cell(row=r, column=j, value=f'=SUMIFS({PR}!${col}$4:${col}${plast},{PR}!$B$4:$B${plast},$A{r},{PR}!$D$4:$D${plast},"{PH[p][lg]}")')
                c.number_format = USD
            c = ws.cell(row=r, column=6, value=f"=SUM(B{r}:E{r})"); c.number_format = USD
            r += 1
        ws.cell(row=r, column=1, value=L["total"][lg]).font = BOLD
        for j in range(2, 7):
            c = ws.cell(row=r, column=j, value=f"=SUM({CL(j)}{top}:{CL(j)}{r-1})"); c.number_format = USD; c.font = BOLD
        tr = r; r += 1
        ws.cell(row=r, column=1, value=L["cum"][lg])
        for j in range(2, 6):
            c = ws.cell(row=r, column=j, value=f"=SUM($B{tr}:{CL(j)}{tr})"); c.number_format = USD
        blocks[bk] = tr
        r += 2
    widths(ws, [34, 18, 18, 18, 18, 18])
    PS = q(names["ps"])

    # ---------------- Ispravke
    ws = wss["fx"]
    ws["A1"] = SHEETS["fx"][lg] + " — v11 → v12"; ws["A1"].font = TFONT
    ws["A2"] = T("Prioritet 1 = pre slanja investitorima; 2 = u verziji 12; 3 = kad stigne red.",
                 "Priority 1 = before sending to investors; 2 = in version 12; 3 = when convenient.",
                 "Приоритет 1 = до отправки инвесторам; 2 = в версии 12; 3 = по возможности.")[lg]
    header(ws, 3, ["id","prio","topic","where","now","should","why"], lg)
    for i, (p, tp, wh, now, sh, why) in enumerate(FIX, 4):
        for j, v in enumerate([i-3, int(p), tp[lg], wh[lg], now[lg], sh[lg], why[lg] if not isinstance(why, str) else why], 1):
            c = ws.cell(row=i, column=j, value=v); c.alignment = WRAP
    ws.freeze_panes = "C4"
    widths(ws, [5, 9, 24, 28, 36, 60, 46])

    # ---------------- Pregled
    ws = wss["ov"]
    ws["A1"] = TITLE[lg]; ws["A1"].font = Font(bold=True, size=16)
    ws["A2"] = L["legend"][lg]
    ws["A4"] = L["ovkey"][lg]; ws["A4"].font = BOLD
    key = [
     (L["pkg"][lg], f"={CHIP}"),
     (L["pkgam"][lg], f"={q(names['chip'])}!$B$15"),
     (T("Duo kartica: BOM","Duo card: BOM","Карта Duo: BOM")[lg], f"={DUOB}"),
     (T("Duo kartica: prodajna cena","Duo card: sale price","Карта Duo: цена продажи")[lg], f"={DUOP}"),
     (T("Quad uređaj: BOM","Quad box: BOM","Устройство Quad: BOM")[lg], f"={QB}"),
     (T("Quad uređaj: prodajna cena","Quad box: sale price","Устройство Quad: цена продажи")[lg], f"={QP}"),
    ]
    r = 5
    for a, f in key:
        ws.cell(row=r, column=1, value=a); c = ws.cell(row=r, column=2, value=f); c.number_format = USD; r += 1
    r += 1
    ws.cell(row=r, column=1, value=L["procph"][lg]).font = BOLD
    for j, v in enumerate(["", "min", "max"], 1):
        pass
    ws.cell(row=r, column=2, value="min").font = BOLD; ws.cell(row=r, column=3, value="max").font = BOLD
    r += 1
    for j, p in enumerate(PH_ORDER):
        ws.cell(row=r, column=1, value=f"{PH[p][lg]} ({PH_MONTHS[p]})")
        for k, bk in ((2, "summin"), (3, "summax")):
            c = ws.cell(row=r, column=k, value=f"={PS}!{CL(2+j)}{blocks[bk]}"); c.number_format = USD
        r += 1
    ws.cell(row=r, column=1, value=L["total"][lg]).font = BOLD
    for k, bk in ((2, "summin"), (3, "summax")):
        c = ws.cell(row=r, column=k, value=f"={PS}!F{blocks[bk]}"); c.number_format = USD; c.font = BOLD
    r += 1
    ws.cell(row=r, column=1, value=L["nosal"][lg]).font = Font(italic=True, color="C00000")
    r += 2
    ws.cell(row=r, column=1, value=L["cmp"][lg]).font = BOLD; r += 1
    ws.cell(row=r, column=1, value=L["cmpn"][lg]); r += 1
    header(ws, r, ["dev","price","pst","a8","a64","at","pw","a8d","note"], lg); r += 1
    for (dv, pr, pst, a8, a64, at, pw, n) in COMPARE:
        price = f"={DUOP}" if pr == "duo" else (f"={QP}" if pr == "quad" else pr)
        pstv = ST[pst][lg] if isinstance(pst, str) and pst in ST else (pst if isinstance(pst, str) else pst[lg])
        vals = [dv[lg], price, pstv, a8, a64, at, pw, f"=D{r}/B{r}*1000", n if isinstance(n, str) else n[lg]]
        for j, v in enumerate(vals, 1):
            c = ws.cell(row=r, column=j, value=v)
            if j == 2: c.number_format = USD
            if j == 8: c.number_format = "0.0"
            if j in (1, 9): c.alignment = WRAP
        r += 1
    widths(ws, [52, 14, 30, 12, 12, 14, 10, 14, 50])
    return wb

if __name__ == "__main__":
    out = sys.argv[1]
    names = {"sr": "CRYODYNE_K1-22_revD_BOM_nabavka_SR.xlsx", "en": "CRYODYNE_K1-22_revD_BOM_procurement_EN.xlsx", "ru": "CRYODYNE_K1-22_revD_BOM_zakupki_RU.xlsx"}
    for lg in LANGS:
        build(lg).save(f"{out}/{names[lg]}")
        print(lg, "ok")
