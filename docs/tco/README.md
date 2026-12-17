# TCO po agentu (10. dec 2026, ažurirano 17. dec)

`CRYODYNE_K1_TCO.pdf`: ukupni trošak po agentu za Duo i Quad na 22 i 14/16 nm prema GPU-u iz 2029
(granična cena GPU-a, osetljivost, zaključci). Pitanje Q-021 u `DECISIONS.md`.

- Proračun: `cd step2 && python3 tco_3y.py` (oko 5 minuta); grafikon: `python3 tco_chart.py`
- Tabele u `tables/` generiše skripta; ne menjati ih ručno.
- PDF: `cd docs/tco && xelatex CRYODYNE_K1_TCO.tex` (dva puta), font Inter.
