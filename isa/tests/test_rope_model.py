"""Task 85: equation (3), the timing of DMA.ROPE / DMA.ROPE2 as the rotation engine of rtl/xcry_rope.v (PR 51) does it.

e = max(c_r, ceil(h / L), w_r) cycles a row, c_r = ceil(l / 3) + 2 (l SRAM lines of x lo, x hi, cos, sin);
DMA.ROPE from local SRAM = setup + positions + n e + fill. The RTL numbers below come from Icarus runs with 0 bytes
of difference from xcrysim (rtl/results/rope_model.md); this file checks that the model keeps to them.
"""
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import xcrysim as X  # noqa: E402
from xcrysim import fp  # noqa: E402
from test_v044 import rope_chip, SRC, Y  # noqa: E402

# RTL (tb_dma.v, Icarus), DMA.ROPE of n FP8 rows, R = 128, BF16 table, source in the tile SRAM (copy skipped)
RTL_ROPE_FP8 = {16: 84, 32: 150, 64: 282, 128: 542}


def _rope(n, L=16, W=64, dt=fp.FP8E4M3, model=None, R=128):
    tim = dict(kvrot_pairs_per_cycle=L, kvrot_write_bytes_per_cycle=W)
    if model:
        tim["kvrot_model"] = model
    ch, *_ = rope_chip(n, R, R, dt, dt, src_base=SRC, timing=tim)
    return ch.run()


def test_default_is_eq3():
    assert Y["timing"]["kvrot_model"] == "eq3"


@pytest.mark.parametrize("n", sorted(RTL_ROPE_FP8))
def test_eq3_keeps_to_the_rtl_within_3_percent(n):
    # whole program: wfi and the semaphore add a few cycles around the DMA, on both sides of the comparison
    t = _rope(n)
    assert abs(t - RTL_ROPE_FP8[n]) <= 0.03 * RTL_ROPE_FP8[n] + 6


def test_32_lanes_gain_nothing_as_in_the_rtl():
    # RTL: 282 cycles with 16 lanes / 64 B and with 32 lanes / 128 B (the reading of the rows limits the engine)
    assert _rope(64, 32, 128) == _rope(64, 16, 64)
    # equation (2) said half
    assert _rope(64, 32, 128, model="eq2") < 0.6 * _rope(64, 16, 64, model="eq2")


def test_row_cost_grows_with_the_lines_read():
    # BF16 keys: 8 lines a row (ceil(8 / 3) + 2 = 5 cycles) against 6 for FP8 (4 cycles); RTL 344 against 282
    assert _rope(64, dt=fp.BF16) - _rope(64) == 64


def test_models_by_name():
    # the copy skip makes the passes of the PR 49 prototype equal to setup + lanes here; eq3 adds reading and fill
    assert _rope(64) > _rope(64, model="passes") > _rope(64, model="eq2") - 2
    assert _rope(64, model="eq3") == _rope(64)
    with pytest.raises(ValueError, match="kvrot_model"):
        _rope(16, model="eq9")


def _groups(n, K, rd, e=4, posc=4, fill=10):
    from test_v044 import chip
    ch = chip(["wfi"], timing=dict(kvrot_groups_in_flight=K))
    return ch._rope2_groups(n, e, rd, posc, fill)


def test_rope2_one_group_does_not_depend_on_the_window():
    # 16 rows are one group: nothing to fetch ahead (RTL 140 -> 138 cycles)
    assert _groups(16, 1, 200) == _groups(16, 2, 200) == _groups(16, 4, 200)


def test_rope2_read_bound_without_latency():
    # xcrysim's LPDDR5X has no latency, so a group arrives 16 a cycles after it is asked for whatever the window: the
    # window only shortens the RTL, where each group of pass A waits about 44 cycles (rtl/results/rope_groups.md §5)
    assert _groups(64, 1, 384) == _groups(64, 2, 384) == _groups(64, 4, 384)
    # never faster than reading every row, nor than rotating every row
    t = _groups(64, 2, 384)
    assert t >= 4 + 384 and t >= 4 + 16 + 64 * 4


def test_rope2_engine_bound_when_the_read_is_fast():
    # instant read: the engine takes the groups up to K at once, so the bubbles between groups drop
    assert _groups(64, 2, 0) == 4 + 64 * 4 + 7 + 10
    assert _groups(64, 1, 0) == 4 + 64 * 4 + 3 * 7 + 10
