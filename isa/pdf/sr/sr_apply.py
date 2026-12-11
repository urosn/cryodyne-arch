import json, glob, re
U = json.load(open('/tmp/work/sr_units.json'))
src = open('/tmp/work/cryodyne-arch/isa/pdf/build_v035.py').read()
T = {}
for f in sorted(glob.glob('/tmp/work/sr/t*.txt')):
    for ln in open(f).read().split('\n'):
        if not ln.strip(): continue
        i, t = ln.split('\t', 1); T[int(i)] = t
out, pos = [], 0
for i, u in enumerate(U):
    if i not in T: continue
    t = T[i]
    assert '"""' not in t and not t.endswith('"'), i
    lit = ('f' if u['isf'] else '') + '"""' + t + '"""'
    out.append(src[pos:u['a']]); out.append(lit); pos = u['b']
out.append(src[pos:])
s = ''.join(out)
s = s.replace('import drawings_en as D', 'import drawings_sr as D')
s = s.replace('"CRYODYNE_K1-22rD-48_Xcry_ISA_v0.3.5.pdf"', '"CRYODYNE_K1-22rD-48_Xcry_ISA_v0.3.5_SR.pdf"')
open('/tmp/work/cryodyne-arch/isa/pdf/build_v035_sr.py', 'w').write(s)
print(len(T))
