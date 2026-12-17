"""Generise XCRY_REFERENCA.md iz xcry.yaml (jedini izvor istine). Pokretanje: python3 gen_ref.py"""
import os
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from xcrysim import isa_def  # noqa: E402

GROUPS = [("custom-0", 0, "Deskriptori tenzora"), ("custom-0", 1, "DMA"), ("custom-0", 2, "Sistolicki niz (MX0 / MX1)"),
          ("custom-1", 0, "Vektorska jedinica: aritmetika i funkcije"), ("custom-1", 1, "Vektorska jedinica: memorija i redukcije"),
          ("custom-2", 0, "Jedinica stanja (STU)"), ("custom-2", 3, "Jedinica stanja: asinhroni koraci (STU.GDN)"), ("custom-2", 1, "Sinhronizacija"), ("custom-2", 2, "Mreza na cipu (NoC)")]


def main():
    y, table = isa_def.load()
    insts = y["instructions"]
    out = [f"# Xcry {y['version']} — referenca instrukcija", "",
           f"Generisano iz `isa/xcry.yaml` ({y['date']}). Ne menjati rucno.", "",
           f"Ukupno: **{len(insts)} instrukcija** ({sum(1 for i in insts if not i.get('sync'))} asinhronih, "
           f"{sum(1 for i in insts if i.get('sync'))} sinhronih). Sistolicki nalozi postoje u dva primerka, "
           "MX0.* i MX1.*, po jedan za svaki niz u polju.", "", "## Formati", ""]
    for k, f in y["formats"].items():
        out.append(f"- **{k}**: " + ", ".join(f"`{n}[{a}:{b}]`" for n, (a, b) in f["fields"].items())
                   + (f" — {f['note']}" if "note" in f else ""))
    out += ["", "## Tipovi podataka", "", "| Kod | Tip | Bita | Blok |", "| --- | --- | --- | --- |"]
    for c, d in y["dtypes"].items():
        out.append(f"| 0x{c:X} | {d['name']} | {d['bits']} | {d.get('block', '')} {d.get('scale', '')} |")
    for space, f3, title in GROUPS:
        rows = [i for i in insts if i["opcode"] == space and
                (i["funct3"] == f3 or (isinstance(i["funct3"], list) and f3 in i["funct3"]))]
        out += ["", f"## {title} ({space}, funct3 = {f3 if f3 != 2 or space != 'custom-0' else '2 / 3'})", "",
                "| Instrukcija | Format | Kod | Operandi | Vrsta | Semantika |", "| --- | --- | --- | --- | --- | --- |"]
        for i in rows:
            code = i.get("op", i.get("funct7", i.get("sub")))
            kind = "sinhrona" if i.get("sync") else f"asinhrona ({i.get('unit')})"
            if i.get("ext"):                       # 0.4.3: postoji samo na reviziji sa tim prosirenjem
                kind += f", {i['ext']}"
            name = i["name"].replace("MX.", "MXn.")
            pseudo = i["pseudo"].replace("|", "\\|")
            out.append(f"| `{name}` | {i['format']} | {code} | {i.get('operands', '')} | {kind} | `{pseudo}` |")
    out += ["", "## Kontrolni registri (CSR)", "", "| CSR | Adresa | Opis |", "| --- | --- | --- |"]
    for k, c in sorted(y["csr"].items(), key=lambda kv: kv[1]["addr"]):
        out.append(f"| `{k}` | 0x{c['addr']:03X} | {c['desc']} |")
    revs = y.get("revisions") or {}
    vals = ", ".join(f"rev {r}: 0x{isa_def.isa_csr_value(y, r):08X}" for r in revs)
    out += ["", "## Verzija i profil polja (P-009)", "",
            f"`xcry_isa` ({vals}; glavna.sporedna = {y['version'].rsplit('.', 1)[0]}); "
            "nedodeljene reci u custom-0..3 izazivaju ILLEGAL, kao i instrukcija prosirenja koje revizija nema. "
            "Politika: `isa/XCRY_VERZIJE.md`.", ""]
    for name, tp in y["tile_profile"].items():
        out += [f"### Profil {name} (`xcry_tprof` = {tp['id']})", "", "| Parametar | Vrednost |", "| --- | --- |"]
        out += [f"| {k} | {v} |" for k, v in tp.items() if k != "id"]
    ext = y.get("extensions") or {}
    out += ["", "### Opciona prosirenja", ""]
    out += [f"- `{n}`: bit {e['bit']} u xcry_isa[31:16]" + (f" (trazi {', '.join(e['requires'])})" if e.get("requires") else "")
            + (f" — {e['desc']}" if e.get("desc") else "") for n, e in ext.items()] or ["Nema (do Xcry 1.0)."]
    if revs:
        out += ["", "### Revizije cipa", "", "| Revizija | Cipovi | Profil polja | Prosirenja | xcry_isa |", "| --- | --- | --- | --- | --- |"]
        out += [f"| {r} | {rv['chips']} | {rv['tile_profile']} | {', '.join(rv.get('extensions') or []) or 'nema'} | "
                f"0x{isa_def.isa_csr_value(y, r):08X} |" for r, rv in revs.items()]
    out += ["", "## Vremenski model simulatora (procena)", "", "| Parametar | Vrednost |", "| --- | --- |"]
    for k, v in y["timing"].items():
        out.append(f"| {k} | {v} |")
    with open(os.path.join(HERE, "XCRY_REFERENCA.md"), "w", encoding="utf8") as f:
        f.write("\n".join(out) + "\n")
    print(len(insts), "instrukcija")


if __name__ == "__main__":
    main()
