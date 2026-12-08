"""Generise XCRY_REFERENCA.md iz xcry.yaml (jedini izvor istine). Pokretanje: python3 gen_ref.py"""
import os
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from xcrysim import isa_def  # noqa: E402

GROUPS = [("custom-0", 0, "Deskriptori tenzora"), ("custom-0", 1, "DMA"), ("custom-0", 2, "Sistolicki niz (MX0 / MX1)"),
          ("custom-1", 0, "Vektorska jedinica: aritmetika i funkcije"), ("custom-1", 1, "Vektorska jedinica: memorija i redukcije"),
          ("custom-2", 0, "Jedinica stanja (STU)"), ("custom-2", 1, "Sinhronizacija"), ("custom-2", 2, "Mreza na cipu (NoC)")]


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
            name = i["name"].replace("MX.", "MXn.")
            pseudo = i["pseudo"].replace("|", "\\|")
            out.append(f"| `{name}` | {i['format']} | {code} | {i.get('operands', '')} | {kind} | `{pseudo}` |")
    out += ["", "## Vremenski model simulatora (procena)", "", "| Parametar | Vrednost |", "| --- | --- |"]
    for k, v in y["timing"].items():
        out.append(f"| {k} | {v} |")
    with open(os.path.join(HERE, "XCRY_REFERENCA.md"), "w", encoding="utf8") as f:
        f.write("\n".join(out) + "\n")
    print(len(insts), "instrukcija")


if __name__ == "__main__":
    main()
