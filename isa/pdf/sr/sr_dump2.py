import json, re, sys
U = json.load(open('/tmp/work/sr_units2.json'))
def inner(p):
    m = re.match(r"([rbfuRBFU]*)('''|\"\"\"|'|\")", p)
    pre, q = m.group(1), m.group(2)
    return 'f' in pre.lower(), p[len(pre) + len(q):-len(q)]
for i, u in enumerate(U):
    parts = [inner(p) for p in u['pieces']]
    isf = any(f for f, _ in parts)
    c = "".join((t if f or not isf else t.replace("{", "{{").replace("}", "}}")) for f, t in parts)
    u['isf'], u['content'] = isf, c
json.dump(U, open('/tmp/work/sr_units2.json', 'w'), ensure_ascii=False, indent=0)
a, b = int(sys.argv[1]), int(sys.argv[2])
for i in range(a, min(b, len(U))):
    print(f"{i}\t{U[i]['line']}\t{U[i]['content']}")
