"""Tasks from the RTL prototype applied to xcrysim: 50 (D-017 drain port), 61 (controller hashing)."""
import os
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import xcrysim as X                     # noqa: E402
from xcrysim import fp                  # noqa: E402
from xcrysim.machine import Desc        # noqa: E402
from xcrysim.noc import dram_controller  # noqa: E402


def _st_cycles(dt, port):
    ch = X.Chip([X.assemble("MX0.ST td0, acc0, s=1\nSEM.WAIT sem1\nwfi")], timing=dict(mx_drain_port_bytes=port))
    ch.tiles[0].td[0] = Desc(0x0, 64, 64, 256, dt)
    return ch.run()


def test_fp32_rows_take_two_cycles_on_a_128_byte_drain_port():
    assert _st_cycles(fp.FP32, 128) - _st_cycles(fp.FP32, 0) == 64      # 64 rows x (2 - 1)
    assert _st_cycles(fp.FP8E4M3, 128) == _st_cycles(fp.FP8E4M3, 0)


def test_xor_hash_spreads_2kb_strided_rows():
    T0, T1 = dict(dram_hash="none"), dict(dram_hash="xor")
    rows = [r * 2048 for r in range(8)]
    assert {dram_controller(a, T0) for a in rows} == {0}
    assert {dram_controller(a, T1) for a in rows} == set(range(8))
