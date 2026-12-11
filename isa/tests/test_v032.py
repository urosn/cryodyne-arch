"""Tests for xcc / xcrysim 0.3.2: 32 semaphores, exceptions, watchdog, recovery, DMA windows, chip link,
NoC contention model, streamed GDN layer, attention prefill, bank assignment, MLIR lowering."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "xcc"))
import xcrysim as X  # noqa: E402
from xcrysim import fp  # noqa: E402
from xcrysim.machine import CHIP_TILE_BASE, CHIP_TILE_STRIDE  # noqa: E402


def desc(td, base, rows, cols, dt=7, basehi=0):
    return [f"li t0, {base}", f"TD.SET {td}, t0, base", f"li t0, {basehi}", f"TD.SET {td}, t0, basehi",
            f"li t0, {rows}", f"TD.SET {td}, t0, rows", f"li t0, {cols}", f"TD.SET {td}, t0, cols",
            f"TD.SET {td}, t0, stride", f"li t0, {dt}", f"TD.SET {td}, t0, dt"]


def prog(lines):
    return X.assemble("\n".join("    " + x for x in lines) + "\n")


def test_32_semaphores_dma_signals_sem20():
    src = desc("td0", 0x1000, 4, 64) + desc("td1", 0, 4, 64) + ["DMA.2D td0, td1, s=20", "SEM.WAIT sem20", "wfi"]
    ch = X.Chip([prog(src)])
    ch.mem.put(0, bytes(range(256)))
    ch.run()
    assert ch.mem.get(0x1000, 256) == bytes(range(256))
    with pytest.raises(X.AsmError):
        X.assemble("DMA.2D td0, td1, w=20\n")          # w is a 4-bit field: sem0..sem15


def test_watchdog_traps_with_waiting_pc():
    src = ["li t0, 2", "csrw xcry_wdog, t0", "SEM.WAIT sem3", "wfi"]
    ch = X.Chip([prog(src)], traps=True)
    ch.run()
    tr = ch.tiles[0].trap
    assert tr["name"] == "WDOG" and tr["pc"] == 2 and 2048 <= tr["cycle"] <= 2060
    ch2 = X.Chip([prog(src)])
    with pytest.raises(X.DeadlockError, match="watchdog"):
        ch2.run()


def test_unit_exception_stops_queue_and_records_epc():
    bad = 0x7F_0000_0000 & 0xFFFFFFFF                   # basehi 0x7F: no region
    src = (desc("td0", 0x1000, 4, 64) + desc("td1", bad, 4, 64, basehi=0x7F) +
           ["DMA.2D td0, td1, s=1"] + desc("td2", 0x2000, 4, 64) + ["DMA.2D td2, td0, s=2", "SEM.WAIT sem1", "wfi"])
    ch = X.Chip([prog(src)], traps=True)
    ch.run()
    tr = ch.tiles[0].trap
    assert tr["name"] == "RANGE" and tr["unit"] == "DMA" and ch.tiles[0].csr["xcry_epc"] == tr["pc"] == 22
    assert ch.tiles[0].stats["dma_bytes"] == 0          # the later order in the same queue never started


def test_controller_recovers_kernel_and_other_partition_runs():
    # tiles 0 and 1 form a kernel: tile 1 faults, tile 0 waits for it and is caught by the watchdog;
    # tile 2 belongs to another partition and finishes its own work.
    t0 = ["li t0, 1", "csrw xcry_wdog, t0", "SEM.WAIT sem4", "wfi"]
    t1 = desc("td0", 0x1000, 4, 64) + desc("td1", 0, 4, 64, basehi=0x7F) + ["DMA.2D td0, td1, s=1", "SEM.WAIT sem1",
                                                                          "li t1, 0", "SEM.SIGNAL.R sem4, t1", "wfi"]
    t2 = desc("td0", 0x1000, 64, 64) + desc("td1", 0, 64, 64) + ["DMA.2D td0, td1, s=1", "SEM.WAIT sem1", "wfi"]
    ch = X.Chip([prog(t0), prog(t1), prog(t2)], traps=True)
    ch.run()
    names = {r["tile"]: r["name"] for r in ch.trap_log}
    assert names == {1: "RANGE", 0: "WDOG"} and ch.tiles[2].trap is None
    recs = ch.recover(0b011)
    assert sorted(r["tile"] for r in recs) == [0, 1] and all(s == 0 for s in ch.tiles[0].sem)
    ch.restart(0, prog(["li t0, 7", "wfi"]))
    ch.run()
    assert ch.tiles[0].x[5] == 7 and not ch.tiles[0].in_reset


def test_dma_windows_raise_prot():
    src = desc("td0", 0x1000, 4, 64) + desc("td1", 0x4000, 4, 64, basehi=0x80) + ["DMA.2D td0, td1, s=1",
                                                                                  "SEM.WAIT sem1", "wfi"]
    ch = X.Chip([prog(src)], traps=True)
    ch.tiles[0].windows = [(("dram", 0), 0, 0x1000, False)]          # only the first 4 KB of LPDDR, read-only
    ch.run()
    assert ch.tiles[0].trap["name"] == "PROT"
    ch = X.Chip([prog(src)], traps=True)
    ch.tiles[0].windows = [(("dram", 0), 0, 0x8000, False)]
    ch.run()
    assert ch.tiles[0].trap is None


def test_semaphore_overflow_saturates():
    src = desc("td0", 0x1000, 1, 64) + desc("td1", 0, 1, 64) + ["DMA.2D td0, td1, s=5"] * 1 + ["wfi"]
    ch = X.Chip([prog(src)], traps=True)
    ch.tiles[0].sem[5] = 255
    ch.run()
    assert ch.tiles[0].sem[5] == 255 and ch.tiles[0].trap["name"] == "SEM_OVF"


def test_noc_send_to_halted_tile_is_noc_err():
    send = (desc("td0", 0x0100_1000, 4, 64, basehi=0x01) + desc("td1", 0, 4, 64) +   # tile 1, offset 0x1000
            ["li t2, 3000", "lp: addi t2, t2, -1", "bnez t2, lp", "NOC.SEND td0, td1, s=2", "wfi"])
    dead = ["li t0, 1", "csrw xcry_wdog, t0", "SEM.WAIT sem9", "wfi"]
    ch = X.Chip([prog(send), prog(dead)], traps=True)
    ch.mem.put(0, bytes([1]) * 256)
    ch.run()
    names = sorted((r["tile"], r["name"]) for r in ch.trap_log)
    assert (1, "WDOG") in names and (0, "NOC_ERR") in names
    assert ch.mem.get(0x1000, 4, tile=1) == bytes(4)    # no write into the halted tile


def _two_chip(tm=None, link_down=False):
    # chip 0 tile 0 copies 64 KB into SRAM of chip 1 tile 0 and signals it over the chip link
    dst = CHIP_TILE_BASE + 1 * CHIP_TILE_STRIDE + 0x4000
    t0 = (desc("td1", 0, 64, 1024) + desc("td0", dst & 0xFFFFFFFF, 64, 1024, basehi=dst >> 32) +
          ["DMA.2D td0, td1, s=1", "SEM.WAIT sem1", f"li t1, {0x100 | (1 << 5) | 0}", "SEM.SIGNAL.R sem6, t1", "wfi"])
    t2 = ["li t0, 4", "csrw xcry_wdog, t0", "SEM.WAIT sem6", "csrr t3, xcry_cyc", "wfi"]
    ch = X.Chip([prog(t0), None, prog(t2), None], chips=2, traps=True, timing=tm)
    if link_down:
        ch.link_up[(0, 1)] = False
    data = bytes((i * 7) & 0xFF for i in range(65536))
    ch.mem.put(0, data, tile=0)
    ch.run()
    return ch, data


def test_chip_link_copy_and_remote_semaphore():
    ch, data = _two_chip()
    assert ch.mem.get(0x4000, 65536, tile=2) == data
    assert ch.tiles[2].x[28] > 450                    # the remote signal pays the link latency
    ch, _ = _two_chip(dict(noc_model="mesh"))
    assert ch.mem.get(0x4000, 65536, tile=2) == data
    assert ch.tiles[2].x[28] > 65536 / (3 * 31)       # three x8 ports


def test_chip_link_down_is_link_err():
    ch, _ = _two_chip(link_down=True)
    assert ch.tiles[0].trap["name"] == "LINK_ERR"
    assert ch.mem.get(0x4000, 16, tile=2) == bytes(16)


def test_noc_mesh_model_limits_lpddr_bandwidth():
    sys.path.insert(0, "/tmp")
    nb = 64 * 1024

    def run(tm):
        progs = [prog(desc("td1", t * nb, 64, 1024, basehi=0x80) + desc("td0", 0, 64, 1024) +
                      ["DMA.2D td0, td1, s=1", "SEM.WAIT sem1", "wfi"]) for t in range(24)]
        ch = X.Chip(progs, dram_bytes=24 * nb, timing=tm)
        return 24 * nb / ch.run()
    ideal = run(None)
    narrow = run(dict(noc_model="mesh", mc_attach_bytes_per_cycle=64, noc_bytes_per_cycle=64))   # 0.3.1 NoC
    wide = run(dict(noc_model="mesh"))                                                         # D-009: 192 B/cycle
    assert ideal > 1000 and narrow < 0.5 * ideal and wide > 1.9 * narrow and wide > 0.9 * ideal


def test_streamed_gdn_layer_on_four_tiles():
    import gdn_layer
    r = gdn_layer.run_layer(T=128, heads=6, tiles=4)
    assert r["err"] < 0.01 and len(r["errs"]) == 6
    assert r["per"] == [[0, 4], [1, 5], [2], [3]]


def test_gdn_prefill_tuned_is_faster():
    import gdn_prefill as G
    base = G.run_prefill(256)
    best = G.tune_prefill(256, iters=2)
    assert best["cycles"] <= base["cycles"] and best["err_o"] < 0.01


@pytest.mark.parametrize("T,d", [(128, 128), (256, 256)])
def test_attention_prefill_matches_reference(T, d):
    import attn_prefill
    r = attn_prefill.run_attn(T, d)
    assert r["err"] < 0.005


def test_bank_assignment_reduces_conflicts():
    import banks
    cfg, before, after = banks.attention_example()
    assert after < before / 2


def test_mlir_linalg_mlp_lowering():
    pytest.importorskip("iree.compiler")
    import mlir_lower
    r = mlir_lower.run(mlir_lower.MLP)
    assert r["err"] < 0.01 and "MX0.CFG" in r["src"]


def test_rtl_mx_array_8x8_matches():
    import shutil
    if not shutil.which("iverilog"):
        pytest.skip("iverilog not installed")
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "rtl"))
    import cosim
    for bf16, tol in ((False, 0.0), (True, 1e-4)):
        W, A = cosim.data(5, bf16, N=8)
        r, lat = cosim.run_rtl(W, A, bf16, 8)
        ref = A.astype(np.float64) @ W.astype(np.float64)
        assert np.max(np.abs(r - ref)) / np.max(np.abs(ref)) <= tol
        assert lat == (2 * 5 if bf16 else 5) + 2 * 8
