"""Tests for Xcry 0.3.7: per-cycle bank arbitration (task 40), ring buffers for streamed GDN heads (task 42),
VQUANT.MX4 / D-014 are in test_v036.py and test_v035.py."""
import os
import sys
import types

import numpy as np

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "xcc"))
from xcrysim import machine as M  # noqa: E402


def _stall(streams, arb="cycle"):
    """Extra cycles per order when the line streams issue together, through machine.Chip._bank_stall."""
    ch = types.SimpleNamespace(t=0, T={"bank_arb": arb})
    tl = types.SimpleNamespace(bank_act=[])
    out = []
    for s in streams:
        m = np.array([1 << (a % 32) for a in s], np.int64)
        ch._bank_masks = lambda tl_, o, d, m=m: m
        out.append(M.Chip._bank_stall(ch, tl, None, len(m)))
    return out


def test_bank_lockstep_shifts_once():
    a = [i * 33 for i in range(64)]                       # stride 2,112 bytes: same bank sequence in lockstep
    b = [1024 + i * 33 for i in range(64)]
    assert _stall([a, b]) == [0, 1]                       # RTL (rtl/xcry_sram.v): 1 cycle
    assert _stall([a, b], "overlap") == [0, 64]           # 0.3.3-0.3.6 estimate


def test_bank_one_bank_takes_turns():
    a = [i * 32 for i in range(64)]                       # stride 2,048 bytes: one bank
    b = [4096 + i * 32 for i in range(64)]
    assert sum(_stall([a, b])) == 64                      # RTL: the two streams alternate, +64 cycles


def test_gdn_ring_long_prefill():
    """Task 42: a streamed head keeps 8 chunks in SRAM, so T = 2,048 fits (it overflowed in 0.3.6)."""
    import gdn_layer as L
    import gdn_prefill as g
    assert g.layout(g.RING * g.C)["_end"] < 2.5 * 2**20 < g.layout(2048)["_end"]     # 2.5 MB of SRAM per tile
    r = L.run_layer(1024, heads=1, tiles=1, check=True)
    assert r["err"] < 1e-2
