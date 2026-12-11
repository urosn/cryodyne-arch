"""Group adjacent string literals of build_v035.py into units; dump those with visible English text."""
import tokenize, io, json, re, ast
src = open('/tmp/work/cryodyne-arch/isa/pdf/build_v035_sr.py').read()
toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
lines = src.split('\n')
def off(pos):
    r, c = pos
    return sum(len(l) + 1 for l in lines[:r - 1]) + c
units, cur = [], []
SKIP = {tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT}
FST = getattr(tokenize, 'FSTRING_START', None)
i = 0
# python 3.12 f-strings are split into FSTRING_START..END; rebuild literal spans
spans = []
depth = 0; start = None
for t in toks:
    if FST is not None and t.type == FST:
        if depth == 0: start = t.start
        depth += 1
    elif FST is not None and t.type == tokenize.FSTRING_END:
        depth -= 1
        if depth == 0: spans.append((start, t.end))
    elif depth == 0 and t.type == tokenize.STRING:
        spans.append((t.start, t.end))
    elif depth == 0 and t.type not in SKIP:
        spans.append(None)
# group adjacent
groups, g = [], []
for sp in spans:
    if sp is None:
        if g: groups.append(g); g = []
    else:
        g.append(sp)
if g: groups.append(g)
out = []
for g in groups:
    a, b = off(g[0][0]), off(g[-1][1])
    text = src[a:b]
    pieces = [src[off(x[0]):off(x[1])] for x in g]
    if pieces[0].startswith(('"""', "'''")) or pieces[0].startswith(('r"', "r'")): continue
    vis = re.sub(r"\{[^{}]*\}", "", "".join(pieces))
    if not re.search(r'[A-Za-z]{2,}', vis) or not re.search(r'\b(the|and|of|with|in|on|per|cycles?|tokens?|tiles?|heads?|lanes|only|from|as|none|new|all|measured|simulated|scaled|estimate|weights|passes|context|spec|links|ports|err|split|over|each|routed|experts|chunked|recurrence|attention|causal|plain|parts|inversion|moved|work|both|arrays|tests|rows|cols|chip|chips|read|version|drafted|draft|bit|of)\b', vis): continue
    out.append(dict(a=a, b=b, line=g[0][0][0], pieces=pieces))
json.dump(out, open('/tmp/work/sr_units2.json', 'w'), ensure_ascii=False, indent=0)
print(len(out), sum(len(''.join(u['pieces'])) for u in out))
