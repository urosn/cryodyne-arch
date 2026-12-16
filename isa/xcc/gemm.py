"""GEMM code generator for Xcry v0.3 (proof of concept).

Schedule (per tile): output column blocks of 64 are processed two at a time, block 2p on MX0 and
block 2p+1 on MX1. Each array has two weight buffers (A/B for MX0, C/D for MX1) guarded by
'full' and 'free' semaphores. Successive passes alternate acc0/acc1, so MX.ST of pass p drains
while pass p+1 already computes. Finally all tiles meet at a barrier.
Semaphores: MX0 full A,B = 1,2 free A,B = 3,4; MX1 full C,D = 5,6 free C,D = 7,8.
"""
import numpy as np

FP8, BF16 = 3, 1


def _desc(td, rows, cols, stride, dt, base_reg=None, basehi=None):
    out = [f"    li t0, {rows}", f"    TD.SET {td}, t0, rows", f"    li t0, {cols}", f"    TD.SET {td}, t0, cols",
           f"    li t0, {stride}", f"    TD.SET {td}, t0, stride", f"    li t0, {dt}", f"    TD.SET {td}, t0, dt"]
    if basehi is not None:
        out += [f"    li t0, {basehi}", f"    TD.SET {td}, t0, basehi"]
    if base_reg:
        out += [f"    TD.SET {td}, {base_reg}, base"]
    return out


def gen_gemm(M, K, N, tiles, act=1):
    """Returns assembly text for one tile; per-tile values come in registers:
    a0 = A address, a1 = byte offset of this tile's first W column in LPDDR, a2 = address of this
    tile's C slice (M x N/tiles, BF16), a3..a6 = four 4 KB weight buffers, a7 = barrier mask."""
    assert M <= 256 and K % 128 == 0 and N % (256 * tiles) == 0, "M<=256, K%128==0, N%(256*tiles)==0"
    Nt = N // tiles
    L = [f"# xcc gemm: C[{M}x{N}] = act{act}(A[{M}x{K}] @ W[{K}x{N}]), {tiles} tiles, {Nt} columns per tile"]
    L += _desc("td0", M, 64, K, FP8, "a0")                                  # A block
    for td in ("td1", "td5"):                                                # W sources in LPDDR
        L += _desc(td, 64, 64, N, FP8, basehi=0x80)
    for td, reg in (("td2", "a3"), ("td3", "a4"), ("td6", "a5"), ("td7", "a6")):
        L += _desc(td, 64, 64, 64, FP8, reg)
    L += _desc("td4", M, 64, Nt * 2, BF16)                                   # C block, local slice (base per store)
    L += [f"    li t0, {act}", "    MX0.CFG t0, f0", "    MX1.CFG t0, f0"]
    L += [f"    SEM.SIGNAL sem{s}" for s in (3, 4, 7, 8)]
    L += ["    li s2, 0                     # first column block of the pass (0, 2, 4, ...)",
          f"    li t4, {64 * N}", "    li t5, 64", "outer:"]
    for half, acc in ((0, "acc0"), (1, "acc1")):
        lab = f"k{half}"
        L += ["    TD.SET td0, a0, base",
              "    slli t1, s2, 6", "    add t2, a1, t1", "    TD.SET td1, t2, base",      # W column block 2p
              "    addi t2, t2, 64", "    TD.SET td5, t2, base",                            # W column block 2p+1
              f"    MX0.ZERO {acc}", f"    MX1.ZERO {acc}",
              f"    li s3, {K // 128}", f"{lab}:",
              "    DMA.2D td2, td1, s=1, w=3", "    DMA.2D td6, td5, s=5, w=7",
              "    TD.ADV td1, t4", "    TD.ADV td5, t4",
              "    DMA.2D td3, td1, s=2, w=4", "    DMA.2D td7, td5, s=6, w=8",
              "    TD.ADV td1, t4", "    TD.ADV td5, t4",
              "    MX0.LDW td2, s=3, w=1", "    MX0.SWAP", f"    MX0.MM {acc}, td0",
              "    MX1.LDW td6, s=7, w=5", "    MX1.SWAP", f"    MX1.MM {acc}, td0",
              "    TD.ADV td0, t5",
              "    MX0.LDW td3, s=4, w=2", "    MX0.SWAP", f"    MX0.MM {acc}, td0",
              "    MX1.LDW td7, s=8, w=6", "    MX1.SWAP", f"    MX1.MM {acc}, td0",
              "    TD.ADV td0, t5",
              "    addi s3, s3, -1", f"    bnez s3, {lab}",
              "    slli t1, s2, 7", "    add t2, a2, t1", "    TD.SET td4, t2, base", f"    MX0.ST td4, {acc}",
              "    addi t2, t2, 128", "    TD.SET td4, t2, base", f"    MX1.ST td4, {acc}",
              "    addi s2, s2, 2"]
    L += [f"    li t6, {Nt // 64}", "    blt s2, t6, outer", "    FENCE.ACC", "    BAR a7", "    wfi"]
    return "\n".join(L) + "\n"


def run_gemm(M, K, N, tiles, seed=0, timing=None, act=1):
    """Assemble, run on the simulator, compare with NumPy. Returns dict."""
    import xcrysim as X
    from xcrysim import fp
    rng = np.random.default_rng(seed)
    A = fp.round_to(rng.standard_normal((M, K)), fp.FP8E4M3)
    W = fp.round_to(rng.standard_normal((K, N)) * 0.1, fp.FP8E4M3)
    prog = X.assemble(gen_gemm(M, K, N, tiles, act))
    chip = X.Chip([prog] * tiles, dram_bytes=max(32 << 20, K * N + (1 << 20)), timing=timing)
    chip.mem.put(X.DRAM_BASE, fp.to_bytes(W.reshape(-1), fp.FP8E4M3))
    Nt = N // tiles
    abase = 0
    bufs = (M * K + 0xFFF) & ~0xFFF
    cbase = bufs + 4 * 0x1000
    for t in range(tiles):
        chip.mem.put(abase, fp.to_bytes(A.reshape(-1), fp.FP8E4M3), tile=t)
        x = chip.tiles[t].x
        x[10], x[11], x[12] = abase, t * Nt, cbase
        x[13], x[14], x[15], x[16] = bufs, bufs + 0x1000, bufs + 0x2000, bufs + 0x3000
        x[17] = (1 << tiles) - 1
    cyc = chip.run()
    C = np.concatenate([fp.from_bytes(chip.mem.get(cbase, M * Nt * 2, tile=t), fp.BF16, M * Nt).reshape(M, Nt)
                        for t in range(tiles)], axis=1)
    ref = fp.round_to(fp.ACT[act]((A.astype(np.float64) @ W).astype(np.float32)), fp.BF16)
    err = float(np.max(np.abs(C - ref)) / np.max(np.abs(ref)))
    ideal = M * K * N / (2 * 64 * 64 * tiles)     # two arrays per tile
    return dict(cycles=cyc, util=ideal / cyc, err=err, tiles=tiles)
