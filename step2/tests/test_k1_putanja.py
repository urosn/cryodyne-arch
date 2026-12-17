"""Provera da naši uređaji idu kroz K1 putanju simulatora roja (swarm_sim.py).

swarm_sim.py odlučuje po imenu varijante: kada ime počinje sa "K1", uključuje FP4 množenje
dvostrukom brzinom, efikasnost atencije izmerenu na sistoličkom nizu i ostale K1 opcije.
Do 17. dec 2026 tco_3y.py je našim karticama davao ime "TCO_...", pa su u TCO dokumentu
računate bez tih opcija, dok ih je GPU dobijao. Ovi testovi hvataju takvu grešku:

1. svaka skripta u step2/ koja upisuje naš čip u simulator (s.ALLV[ime] = dict(perf, ...))
   daje mu ime sa prefiksom "K1";
2. svaka varijanta u variants.yaml sa rekurentnom jedinicom (rec_unit) ima prefiks "K1",
   osim istraživačkih varijanti koraka 1 (V1_..V10_), koje namerno nisu K1;
3. tco_3y.py i node14_levers.py daju isti broj agenata za iste kartice.

Pokretanje (iz korena repoa): python3 -m pytest -q step2/tests
"""
import ast
import csv
import glob
import os
import re
import sys

import pytest

STEP2 = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RESULTS = os.path.join(STEP2, "results")
sys.path.insert(0, STEP2)

RESEARCH_V = re.compile(r"^V\d+_")      # korak 1: istraživačke varijante pre K1


def _scripts():
    return sorted(p for p in glob.glob(os.path.join(STEP2, "*.py")))


def _is_allv_target(t):
    """s.ALLV[...] ili ALLV[...]"""
    if not isinstance(t, ast.Subscript):
        return False
    v = t.value
    return (isinstance(v, ast.Attribute) and v.attr == "ALLV") or (isinstance(v, ast.Name) and v.id == "ALLV")


def _is_our_chip(value):
    """dict(perf, ...): performanse našeg čipa iz chip_perf/izraza sa rec_unit."""
    return (isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "dict"
            and value.args and isinstance(value.args[0], ast.Name) and value.args[0].id == "perf")


def _leading_text(expr):
    """Početni tekst imena: "K1_X", "K1_TCO_" + ..., f"K1_{...}"."""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        return _leading_text(expr.left)
    if isinstance(expr, ast.JoinedStr) and expr.values and isinstance(expr.values[0], ast.Constant):
        return expr.values[0].value
    return None


def _value_for_name(stmt, name):
    """Vrednost dodeljena imenu u naredbi `name = ...` ili `a, name, b = x, y, z`."""
    if not isinstance(stmt, ast.Assign):
        return None
    for t in stmt.targets:
        if isinstance(t, ast.Name) and t.id == name:
            return stmt.value
        if isinstance(t, ast.Tuple) and isinstance(stmt.value, ast.Tuple):
            for el, val in zip(t.elts, stmt.value.elts):
                if isinstance(el, ast.Name) and el.id == name:
                    return val
    return None


def _registrations(path):
    """(linija, početni tekst imena ili None) za svaki upis našeg čipa u ALLV."""
    tree = ast.parse(open(path, encoding="utf-8").read(), filename=path)
    out = []
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            block = getattr(node, field, None)
            if not isinstance(block, list):
                continue
            for i, st in enumerate(block):
                if not (isinstance(st, ast.Assign) and _is_our_chip(st.value)):
                    continue
                for t in st.targets:
                    if not _is_allv_target(t):
                        continue
                    key = t.slice
                    if isinstance(key, ast.Name):    # ime je promenljiva: najbliža prethodna dodela u istom bloku
                        text = None
                        for prev in reversed(block[:i]):
                            val = _value_for_name(prev, key.id)
                            if val is not None:
                                text = _leading_text(val)
                                break
                    else:
                        text = _leading_text(key)
                    out.append((st.lineno, text))
    return out


def test_skripte_nalaze_upise():
    """Zaštita samog testa: mora da nađe poznate upise (tco_3y, node14_levers, revd_22nm, agent_tco)."""
    found = {os.path.basename(p) for p in _scripts() if _registrations(p)}
    for name in ("tco_3y.py", "node14_levers.py", "revd_22nm.py", "agent_tco.py"):
        assert name in found, f"test ne vidi upis našeg čipa u {name}; proveriti _registrations"


@pytest.mark.parametrize("path", _scripts(), ids=os.path.basename)
def test_nas_cip_ima_k1_ime(path):
    bad = [(ln, txt) for ln, txt in _registrations(path) if not (txt or "").startswith("K1")]
    assert not bad, (f"{os.path.basename(path)}: naš čip upisan u simulator bez prefiksa K1 "
                     f"(linija, početak imena): {bad}. Bez prefiksa swarm_sim ne primenjuje K1 opcije.")


def test_variants_yaml_rec_unit_ima_k1():
    import swarm_sim as s
    bad = [k for k, v in s.ALLV.items()
           if v.get("rec_unit") and not k.startswith("K1") and not RESEARCH_V.match(k)]
    assert not bad, f"varijante sa rec_unit bez prefiksa K1: {bad}"


def _tco_agents():
    with open(os.path.join(RESULTS, "tco_3y.csv"), encoding="utf-8") as f:
        return {r["proizvod"]: (int(r["ag_8k"]), int(r["ag_64k"]), int(r["ag_alati"]))
                for r in csv.DictReader(f) if r["cvor"]}


def _node14_agents(card, node, f_ghz):
    with open(os.path.join(RESULTS, "node14_levers.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["section"] == "A" and r["card"] == card and int(r["node"]) == node and float(r["f_ghz"]) == f_ghz:
                return int(r["agents_8k"]), int(r["agents_64k"]), int(r["agents_alati 512"])
    raise AssertionError(f"node14_levers.csv nema red A za {card}, {node} nm, {f_ghz} GHz")


# proizvod u tco_3y.py -> ista kartica u node14_levers.py (22 nm na 0,90 GHz, 14 nm na 1,15 GHz).
# Quad 22 nm (D-48, 4 čipa) node14_levers.py ne računa, pa ga ovde nema.
PAIRS = [("Duo 22 nm", "D-48 Duo", 22, 0.9),
         ("Duo 14/16 nm", "D-64 Duo", 14, 1.15),
         ("Quad 14/16 nm", "D-64 Quad", 14, 1.15)]


@pytest.mark.parametrize("product,card,node,f_ghz", PAIRS, ids=[p[0] for p in PAIRS])
def test_tco_agenti_isti_kao_node14(product, card, node, f_ghz):
    tco = _tco_agents()[product]
    n14 = _node14_agents(card, node, f_ghz)
    assert tco == n14, (f"{product}: tco_3y.csv daje {tco} agenata (8k/64k/alati), a node14_levers.csv {n14}. "
                        "Ista kartica treba da ima isti broj agenata u obe analize.")
