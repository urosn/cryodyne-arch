"""Tests for Xcry 0.3.9: DMA.NET over K1-link between cards (D-018, task 78, isa/K1LINK.md)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import xcrysim as X  # noqa: E402
from xcrysim.machine import CHIP_TILE_BASE, CHIP_TILE_STRIDE  # noqa: E402

N = 65536


def desc(td, base, rows, cols, dt=7, basehi=0):
    return [f"li t0, {base}", f"TD.SET {td}, t0, base", f"li t0, {basehi}", f"TD.SET {td}, t0, basehi",
            f"li t0, {rows}", f"TD.SET {td}, t0, rows", f"li t0, {cols}", f"TD.SET {td}, t0, cols",
            f"TD.SET {td}, t0, stride", f"li t0, {dt}", f"TD.SET {td}, t0, dt"]


def prog(lines):
    return X.assemble("\n".join("    " + x for x in lines) + "\n")


def _net(card_chips=1, node=1, tile=0, link_down=False, extra=None):
    """Chip 0 tile 0 sends 64 KB with DMA.NET to `tile` of `node` at 0x4000, s = 6; node 1 tile 0 waits for sem 6."""
    t0 = (desc("td1", 0, 64, 1024) + desc("td0", 0x4000, 64, 1024) +
          [f"li t1, {node | tile << 16}", "csrw xcry_netdst, t1", "DMA.NET td0, td1, s=6", "FENCE.ACC",
           "csrr t4, xcry_cyc", "wfi"])
    t2 = ["li t0, 8", "csrw xcry_wdog, t0", "SEM.WAIT sem6", "csrr t3, xcry_cyc", "csrr t5, xcry_node", "wfi"]
    tm = dict(card_chips=card_chips, **(extra or {}))
    ch = X.Chip([prog(t0), None, prog(t2), None], chips=2, traps=True, timing=tm)
    if link_down:
        ch.link_up[(0, 1)] = False
    data = bytes((i * 13) & 0xFF for i in range(N))
    ch.mem.put(0, data, tile=0)
    ch.run()
    return ch, data


def test_dma_net_between_cards_copies_and_signals():
    ch, data = _net()
    assert ch.tiles[0].trap is None and ch.tiles[2].trap is None
    assert ch.mem.get(0x4000, N, tile=2) == data
    assert ch.tiles[2].x[28] > N / 27 + 300           # Ethernet port: 27 B/cycle plus one-way latency
    assert ch.tiles[0].x[29] > N / 27 + 2 * 300       # source completes after the acknowledgement
    assert ch.tiles[2].x[30] == 1                     # xcry_node of chip 1


def test_dma_net_inside_card_uses_raw_link():
    ch, data = _net(card_chips=0)
    assert ch.mem.get(0x4000, N, tile=2) == data
    eth, _ = _net()
    assert ch.tiles[2].x[28] < eth.tiles[2].x[28]     # 3 x 31 B/cycle raw against 27 over Ethernet


def test_switch_latency_adds():
    a, _ = _net()
    b, _ = _net(extra=dict(net_switch_latency=225))
    assert b.tiles[0].x[29] - a.tiles[0].x[29] == 2 * 225


def test_dma_2d_to_other_card_traps_range():
    dst = CHIP_TILE_BASE + 1 * CHIP_TILE_STRIDE + 0x4000
    t0 = desc("td1", 0, 4, 64) + desc("td0", dst & 0xFFFFFFFF, 4, 64, basehi=dst >> 32) + ["DMA.2D td0, td1, s=1", "SEM.WAIT sem1", "wfi"]
    ch = X.Chip([prog(t0), None, None, None], chips=2, traps=True, timing=dict(card_chips=1))
    ch.run()
    assert ch.tiles[0].trap["name"] == "RANGE"
    ch = X.Chip([prog(t0), None, None, None], chips=2, traps=True, timing=dict(card_chips=2))
    ch.run()
    assert ch.tiles[0].trap is None                   # same card: allowed as before


def test_signal_r_to_other_card_traps_range():
    t0 = [f"li t1, {0x100 | 1 << 5}", "SEM.SIGNAL.R sem6, t1", "wfi"]
    ch = X.Chip([prog(t0), None, None, None], chips=2, traps=True, timing=dict(card_chips=1))
    ch.run()
    assert ch.tiles[0].trap["name"] == "RANGE"


def test_dma_net_bad_node_and_link_down():
    ch, _ = _net(node=5)
    assert ch.tiles[0].trap["name"] == "RANGE"
    ch, _ = _net(link_down=True)
    assert ch.tiles[0].trap["name"] == "LINK_ERR"
    assert ch.mem.get(0x4000, 16, tile=2) == bytes(16)


def test_node_csr_is_read_only():
    ch = X.Chip([prog(["li t0, 3", "csrw xcry_node, t0", "wfi"])], traps=True)
    ch.run()
    assert ch.tiles[0].trap["name"] == "ILLEGAL"


def test_k1link_rtl_go_back_n_over_lossy_channel():
    """Task 80: rtl/xcry_k1link.v, two links back to back, 3 % bad FCS and 2 % lost frames each way (Icarus)."""
    import shutil
    import subprocess
    import tempfile
    import pytest
    if not shutil.which("iverilog"):
        pytest.skip("iverilog not installed")
    rtl = os.path.join(os.path.dirname(__file__), "..", "rtl")
    out = os.path.join(tempfile.mkdtemp(), "k1l")
    subprocess.run(["iverilog", "-g2012", "-o", out, os.path.join(rtl, "tb_k1link.v"), os.path.join(rtl, "xcry_k1link.v")],
                   check=True, capture_output=True)
    r = subprocess.run(["vvp", "-n", out], capture_output=True, text=True, timeout=600)
    assert "PASS" in r.stdout, r.stdout
