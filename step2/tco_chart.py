#!/usr/bin/env python3
"""Grafikon granicne cene GPU-a za PDF (TikZ), iz results/tco_breakeven.csv. Pokretanje: python3 tco_chart.py"""
import csv, os
HERE = os.path.dirname(os.path.abspath(__file__))
SC = ["8k", "64k", "alati"]
XS = 0.42   # cm po 1.000 USD
REF = [(8.565, "RTX PRO 6000 na izlasku"), (16.0, "RTX PRO 6000 danas")]


def main():
    rows = list(csv.DictReader(open(os.path.join(HERE, "results", "tco_breakeven.csv"))))
    L = [r"\begin{tikzpicture}[font=\footnotesize]"]
    ymax = len(rows) * 1.5
    for x in range(0, 26, 2):
        L.append(rf"\draw[lite,line width=0.4pt] ({x*XS:.2f},-0.4) -- ({x*XS:.2f},{ymax-0.2:.2f});")
        L.append(rf"\node[mid,anchor=north] at ({x*XS:.2f},-0.4) {{{x}}};")
    L.append(rf"\node[mid,anchor=north] at ({12*XS:.2f},-0.95) {{granična cena GPU-a iz 2029, hiljade USD}};")
    for i, r in enumerate(reversed(rows)):
        y = i * 1.5 + 0.3
        L.append(rf"\node[anchor=east,font=\footnotesize\semi] at (-0.15,{y+0.45:.2f}) {{{r['proizvod']}}};")
        for j, (g, col) in enumerate([("umereno", "swred"), ("jako", "ink")]):
            v = [float(r[f"granica_{g}_{x}"]) / 1000 for x in SC]
            yy = y + 0.65 - j * 0.45
            L.append(rf"\fill[{col}{'!80' if g=='umereno' else '!45'}] ({min(v)*XS:.2f},{yy-0.15:.2f}) rectangle ({max(v)*XS:.2f},{yy+0.15:.2f});")
            L.append(rf"\node[anchor=west,font=\scriptsize,{('swred' if g=='umereno' else 'mid')}] at ({max(v)*XS+0.08:.2f},{yy:.2f}) {{{g}}};")
    for v, lab in REF:
        L.append(rf"\draw[ink,dashed,line width=0.6pt] ({v*XS:.2f},-0.4) -- ({v*XS:.2f},{ymax:.2f});")
        L.append(rf"\node[anchor=south,font=\scriptsize,align=center] at ({v*XS:.2f},{ymax:.2f}) {{{lab}}};")
    L.append(r"\end{tikzpicture}")
    out = os.path.join(HERE, "..", "docs", "tco", "tables", "breakeven_chart.tex")
    open(out, "w").write("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
