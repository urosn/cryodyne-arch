import json, re
P = '/tmp/work/cryodyne-arch/isa/pdf/build_v035_sr.py'
U = json.load(open('/tmp/work/sr_units2.json'))
src = open(P).read()
T = {}
for ln in open('/tmp/work/sr/p2.txt').read().split('\n'):
    if ln.strip():
        i, t = ln.split('\t', 1); T[int(i)] = t
out, pos = [], 0
for i, u in enumerate(U):
    if i not in T: continue
    lit = ('f' if u['isf'] else '') + '"""' + T[i] + '"""'
    out.append(src[pos:u['a']]); out.append(lit); pos = u['b']
out.append(src[pos:]); s = ''.join(out)
EXTRA = [('"A.2 Schedule"', '"A.2 Raspored"'), ('date="11 December 2026"', 'date="11. decembar 2026"'), ('"LPDDR5X traffic"', '"Saobraćaj LPDDR5X"'),
         ('("MX0 · array"', '("MX0 · niz"'), ('"DMA (gather)"', '"DMA (sakupljanje)"'), ('"MX0 · drain (softmax)"', '"MX0 · pražnjenje (softmax)"'),
         ("'BF16 (2 passes, 0.3.1 cell)'", "'BF16 (2 prolaza, ćelija 0.3.1)'")]
for a, b in EXTRA:
    assert a in s, a; s = s.replace(a, b)
SRMAP = {
 "512 routed experts, ~10 tokens each, 22 per tile": "512 rutiranih eksperata, ~10 tokena svaki, 22 po polju",
 "A. BF16 in both arrays (0.3.1)": "A. BF16 u oba niza (0.3.1)",
 "Accumulator port, one column (int->FP32, add)": "Port akumulatora, jedna kolona (int->FP32, sabiranje)",
 "B'. BF16 only in MX1, U/W/E/O moved to MX1": "B'. BF16 samo u MX1, U/W/E/O premešteni u MX1",
 "B. BF16 only in MX1 (MX0 work in FP8)": "B. BF16 samo u MX1 (MX0 radi u FP8)",
 "C'. as C, lo parts with the hi scale": "C'. kao C, niski delovi sa skalom visokog",
 "C. FP8 only, BF16 as FP8 hi/lo (3 passes)": "C. samo FP8, BF16 kao FP8 hi/lo (3 prolaza)",
 "D. as C, inversion chain in plain FP8": "D. kao C, lanac inverzije u običnom FP8",
 "FP32 (reference)": "FP32 (referenca)", "FP8 everywhere": "FP8 svuda", "PE FP8 (0.3)": "PE FP8 (0.3)",
 "PE FP8 + BF16 in 2 passes (0.3.1)": "PE FP8 + BF16 u 2 prolaza (0.3.1)",
 "STU lane (FP32 multiply-add, registered)": "STU traka (FP32 množenje-sabiranje, sa registrom)",
 "causal attention, 16 heads of 256": "kauzalni attention, 16 glava od 256",
 "chunked recurrence, 32 heads (LPDDR5X streamed)": "rekurencija po delovima, 32 glave (iz LPDDR5X)",
 "conv1d (k = 4) + gated RMSNorm on the VPU": "conv1d (k = 4) + gated RMSNorm na VPU-u",
 "estimate": "procena", "estimate: ops / (24 x 64 lanes)": "procena: operacije / (24 x 64 trake)",
 "ideal (0.3.1 simulator)": "idealno (simulator 0.3.1)",
 "mesh, 128 B/cycle links, 192 B/cycle ports": "mreža, veze 128 B/takt, portovi 192 B/takt",
 "mesh, 192 B/cycle links and ports (D-009)": "mreža, veze i portovi 192 B/takt (D-009)",
 "mesh, 64 B/cycle links and ports (0.3.1 spec)": "mreža, veze i portovi 64 B/takt (specifikacija 0.3.1)",
 "router (2048 -> 512) + top-10": "ruter (2048 -> 512) + top-10", "scaled from in_proj": "preračunato iz in_proj",
 "shared expert": "zajednički ekspert", "simulated (256-token blocks)": "simulirano (blokovi od 256 tokena)",
 "simulated on 1 tile, split over 24": "simulirano na 1 polju, podeljeno na 24",
 "simulated on 8 tiles, scaled to 24": "simulirano na 8 polja, preračunato na 24",
 "simulated per expert (weights from LPDDR5X)": "simulirano po ekspertu (težine iz LPDDR5X)",
 "simulated per head, err 0.07 %": "simulirano po glavi, greška 0,07 %", "simulated, err 0.66 %": "simulirano, greška 0,66 %",
 "0.3.1 (tiles, MMZ, pipelined)": "0.3.1 (pločice, MMZ, protočno)",
}
a = '''def tbl(rows, widths, align=None, fs=7.0, hl=()):
    rows = [[fix(c) for c in r] for r in rows]'''
assert a in s
s = s.replace(a, "SRMAP = " + json.dumps(SRMAP, ensure_ascii=False) + '''   # strings from result files


def tbl(rows, widths, align=None, fs=7.0, hl=()):
    rows = [[fix(SRMAP.get(c, c) if isinstance(c, str) else c) for c in r] for r in rows]''', 1)
open(P, 'w').write(s)
print("ok")
