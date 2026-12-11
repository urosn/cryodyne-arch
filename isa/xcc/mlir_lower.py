"""MLIR (linalg on tensors) -> Xcry lowering, prototype (xcc 0.3.2).

Reads a real MLIR module with the upstream Python bindings (shipped in the iree-base-compiler wheel:
`pip install iree-base-compiler`), walks func.func and lowers:
  linalg.matmul           -> tiled MX.LDW / MX.MM / MX.ST on one tile (N blocks of 64 alternate
                             MX0 / MX1, M blocks of up to 256 rows, K blocks of 64)
  linalg.generic (SiLU)   -> fused into the epilogue of the matmul that produces its input
                             (MX.CFG act = 1), recognised from its body: negf, exp, addf, divf
  linalg.fill (zero)      -> folded (MX.MMZ starts every accumulation)
Every tensor gets a buffer in tile SRAM (bump allocator, 256-byte aligned, with the bank skew of
xcc.banks). This is the first step of the compiler path the review asked for (item 25); attention,
GDN and MoE are lowered from xcc's own generators until they get linalg patterns.
"""
import re

import numpy as np

DT = {"bf16": (1, 2), "f32": (0, 4), "f8E4M3FN": (3, 1)}


def _shape(t):
    m = re.match(r"tensor<([0-9x]+)x(\w+)>", str(t))
    dims = [int(x) for x in m.group(1).split("x")]
    return dims, m.group(2)


def _is_silu(op):
    names = [o.operation.name for o in op.regions[0].blocks[0].operations
             if o.operation.name not in ("arith.constant", "linalg.yield")]
    return names == ["arith.negf", "math.exp", "arith.addf", "arith.divf"]


def parse(text):
    """Returns (args, ops): args = [(name, shape, dtype)], ops = list of dicts in program order."""
    from iree.compiler import ir
    ctx = ir.Context()
    mod = ir.Module.parse(text, ctx)
    fn = mod.body.operations[0]
    blk = fn.regions[0].blocks[0]
    names = {}
    args = []
    for i, a in enumerate(blk.arguments):
        nm = f"arg{i}"
        names[a.get_name()] = nm
        args.append((nm,) + tuple(_shape(a.type)))
    ops, ret = [], None
    for op in blk.operations:
        on = op.operation.name
        if on == "func.return":
            ret = names[op.operands[0].get_name()]
            continue
        res = op.results[0].get_name() if len(op.results) else None
        if on == "tensor.empty":
            names[res] = res.lstrip("%")
            ops.append(dict(kind="empty", out=names[res], shape=_shape(op.results[0].type)))
        elif on == "linalg.fill":
            names[res] = names[op.operands[1].get_name()]
            ops.append(dict(kind="fill", out=names[res]))
        elif on == "linalg.matmul":
            a, b, c = (names[op.operands[k].get_name()] for k in range(3))
            names[res] = res.lstrip("%")
            ops.append(dict(kind="matmul", a=a, b=b, c=c, out=names[res], shape=_shape(op.results[0].type)))
        elif on == "linalg.generic":
            if not _is_silu(op):
                raise NotImplementedError("linalg.generic: only SiLU is recognised")
            x = names[op.operands[0].get_name()]
            names[res] = res.lstrip("%")
            ops.append(dict(kind="silu", x=x, out=names[res], shape=_shape(op.results[0].type)))
        else:
            raise NotImplementedError(f"no Xcry lowering for {on}")
    return args, ops, ret


def lower(text):
    """MLIR text -> (Xcry assembly, buffer map, program info)."""
    from gdn_prefill import Gen
    from banks import skew
    args, ops, ret = parse(text)
    # fuse SiLU into the matmul that produces its operand
    fused = {}
    for k, o in enumerate(ops):
        if o["kind"] == "silu":
            prod = [p for p in ops if p.get("out") == o["x"] and p["kind"] == "matmul"]
            if prod:
                prod[0]["act"] = 1
                fused[o["out"]] = o["x"]
    alias = lambda n: fused.get(n, n)
    # buffers
    buf, off = {}, 0
    shapes = {a[0]: (a[1], a[2]) for a in args}
    for o in ops:
        if o["kind"] in ("matmul", "silu", "empty"):
            dims, dt = o["shape"]
            shapes[o["out"]] = (dims, dt)
    for nm, (dims, dt) in shapes.items():
        if nm in fused:
            continue
        nb = int(np.prod(dims)) * DT[dt][1]
        off = skew(off, len(buf))
        buf[nm] = off
        off += nb
    g = Gen()
    g.L.append("# xcc mlir_lower: " + ", ".join(o["kind"] for o in ops))
    TD = {0: (0, 1, 2), 1: (4, 5, 6)}
    nst = [0, 0]
    for o in ops:
        if o["kind"] != "matmul":
            continue
        (M, K), dta = shapes[alias(o["a"])]
        (_, N), dtb = shapes[alias(o["b"])]
        (_, _), dtc = shapes[alias(o["out"])] if alias(o["out"]) in shapes else shapes[o["out"]]
        ca, ea = DT[dta]
        cb, eb = DT[dtb]
        cc, ec = DT[dtc]
        assert M % 64 == 0 and K % 64 == 0 and N % 64 == 0, "M, K, N must be multiples of 64"
        act = o.get("act", 0)
        out = o["out"]
        g.e("FENCE.ACC")                         # operands written by an earlier matmul are complete
        for a in (0, 1):
            g.e(f"li t1, {act}")
            g.e(f"MX{a}.CFG t1, f0")
        g.L.append(f"# {out} = {'silu(' if act else ''}{o['a']} @ {o['b']}{')' if act else ''}: {M}x{K} @ {K}x{N}")
        pas = 0
        for nbk in range(N // 64):
            a = nbk % 2
            tl, tm, ts = TD[a]
            for m0 in range(0, M, 256):
                mr = min(256, M - m0)
                acc = (pas // 2) % 2
                for kb in range(K // 64):
                    g.e(f"MX{a}.LDW {g.desc(tl, buf[alias(o['b'])] + kb * 64 * N * eb + nbk * 64 * eb, 64, 64, N * eb, cb)}")
                    g.e(f"MX{a}.SWAP")
                    g.e(f"MX{a}.{'MMZ' if kb == 0 else 'MM'} acc{acc}, "
                        f"{g.desc(tm, buf[alias(o['a'])] + m0 * K * ea + kb * 64 * ea, mr, 64, K * ea, ca)}")
                g.e(f"MX{a}.ST {g.desc(ts, buf[out] + m0 * N * ec + nbk * 64 * ec, mr, 64, N * ec, cc)}, acc{acc}")
                nst[a] += 1
                pas += 1
    g.e("FENCE.ACC")
    g.e("wfi")
    return "\n".join(g.L) + "\n", buf, dict(args=args, ops=ops, ret=ret, shapes=shapes, fused=fused, out=alias(ret))


def run(text, seed=0, timing=None):
    """Lower, run on xcrysim with random inputs, compare with NumPy evaluation of the module."""
    import xcrysim as X
    from xcrysim import fp
    src, buf, info = lower(text)
    rng = np.random.default_rng(seed)
    chip = X.Chip([X.assemble(src)], timing=timing)
    env = {}
    for nm, dims, dt in info["args"]:
        code = {"bf16": fp.BF16, "f32": fp.FP32, "f8E4M3FN": fp.FP8E4M3}[dt]
        v = fp.round_to(rng.standard_normal(dims) * (0.1 if dims[0] > dims[-1] else 1), code)
        env[nm] = v.astype(np.float64)
        chip.mem.put(buf[nm], fp.to_bytes(np.asarray(v, np.float32).reshape(-1), code))
    for o in info["ops"]:
        if o["kind"] == "matmul":
            env[o["out"]] = env[o["a"]] @ env[o["b"]]
        elif o["kind"] == "silu":
            x = env[o["x"]]
            env[o["out"]] = x / (1 + np.exp(-x))
    cyc = chip.run()
    out = info["out"]
    dims, dt = info["shapes"][out]
    code = {"bf16": fp.BF16, "f32": fp.FP32}[dt]
    got = fp.from_bytes(chip.mem.get(buf[out], int(np.prod(dims)) * DT[dt][1]), code, int(np.prod(dims))).reshape(dims)
    ref = env[info["ret"]]
    err = float(np.max(np.abs(got - ref)) / np.max(np.abs(ref)))
    return dict(cycles=cyc, err=err, src=src, instr=len(src.splitlines()))


MLP = """
func.func @mlp(%x: tensor<128x256xbf16>, %w1: tensor<256x512xbf16>, %w2: tensor<512x256xbf16>) -> tensor<128x256xf32> {
  %e0 = tensor.empty() : tensor<128x512xbf16>
  %h = linalg.matmul ins(%x, %w1 : tensor<128x256xbf16>, tensor<256x512xbf16>) outs(%e0 : tensor<128x512xbf16>) -> tensor<128x512xbf16>
  %e1 = tensor.empty() : tensor<128x512xbf16>
  %a = linalg.generic {indexing_maps = [affine_map<(i, j) -> (i, j)>, affine_map<(i, j) -> (i, j)>],
                       iterator_types = ["parallel", "parallel"]}
       ins(%h : tensor<128x512xbf16>) outs(%e1 : tensor<128x512xbf16>) {
  ^bb0(%v: bf16, %o: bf16):
    %n = arith.negf %v : bf16
    %ex = math.exp %n : bf16
    %one = arith.constant 1.0 : bf16
    %d = arith.addf %one, %ex : bf16
    %s = arith.divf %v, %d : bf16
    linalg.yield %s : bf16
  } -> tensor<128x512xbf16>
  %e2 = tensor.empty() : tensor<128x256xf32>
  %y = linalg.matmul ins(%a, %w2 : tensor<128x512xbf16>, tensor<512x256xbf16>) outs(%e2 : tensor<128x256xf32>) -> tensor<128x256xf32>
  return %y : tensor<128x256xf32>
}
"""
