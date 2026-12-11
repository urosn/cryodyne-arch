"""Task 61: LPDDR5X controller hashing. Mesh model with controller shares from the DRAM addresses
(dram_ctrl_model = address), hash none (offset[10:8]) against xor. Writes results/dram_hash_61.md.

  python3 dram_hash_61.py
"""
import os
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import xcrysim as X   # noqa: E402

DRAM = 0x80 << 32


def desc(td, base, rows, cols, stride, basehi=0):
    return [f"li t0, {base}", f"TD.SET {td}, t0, base", f"li t0, {basehi}", f"TD.SET {td}, t0, basehi",
            f"li t0, {rows}", f"TD.SET {td}, t0, rows", f"li t0, {cols}", f"TD.SET {td}, t0, cols",
            f"li t0, {stride}", f"TD.SET {td}, t0, stride", "li t0, 7", f"TD.SET {td}, t0, dt"]


def prog(lines):
    return X.assemble("\n".join("    " + x for x in lines) + "\n")


def case(ntiles, rows, cols, stride, tile_off):
    """ntiles tiles each read rows x cols bytes with the given DRAM stride, tile t from offset t * tile_off."""
    def run(tm):
        progs = [prog(desc("td1", t * tile_off, rows, cols, stride, basehi=0x80) + desc("td0", 0, rows, cols, cols) +
                      ["DMA.2D td0, td1, s=1", "SEM.WAIT sem1", "wfi"]) for t in range(ntiles)]
        ch = X.Chip(progs, dram_bytes=max(ntiles * tile_off, 1) + rows * stride, timing=tm)
        return ch.run()
    base = dict(noc_model="mesh", dram_ctrl_model="address")
    return dict(uniform=run(dict(noc_model="mesh")), none=run(dict(base, dram_hash="none")),
                xor=run(dict(base, dram_hash="xor")))


CASES = [
    ("1 tile, 64 KB contiguous", 1, 64, 1024, 1024, 0),
    ("1 tile, 64 rows x 256 B, stride 2 KB", 1, 64, 256, 2048, 0),
    ("1 tile, 64 rows x 256 B, stride 16 KB", 1, 64, 256, 16384, 0),
    ("1 tile, 64 rows x 1 KB, stride 4 KB", 1, 64, 1024, 4096, 0),
    ("24 tiles, 16 KB contiguous each", 24, 16, 1024, 1024, 16384),
    ("24 tiles, 16 rows x 256 B, stride 2 KB, tile offset 256 B", 24, 16, 256, 2048, 256),
]


def main():
    L = ["# Task 61: LPDDR5X controller hashing (xcrysim mesh model, cycles)", "",
         "`uniform`: 1/8 of the bytes on each controller (xcrysim until now). `none`: controller = offset[10:8] "
         "(8 x 256 B interleave, as the RTL). `xor`: offset[10:8] ^ offset[13:11] ^ offset[16:14].", "",
         "| Case | uniform | none | xor |", "| --- | ---: | ---: | ---: |"]
    for name, *a in CASES:
        r = case(*a)
        L.append(f"| {name} | {r['uniform']:,} | {r['none']:,} | {r['xor']:,} |")
        print(L[-1], flush=True)
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    open(os.path.join(HERE, "results", "dram_hash_61.md"), "w").write("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
