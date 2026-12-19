"""Generated RTL decoder (rtl/gen_decoder.py -> rtl/xcry_dec.v), point 3 of the change-cost plan (19 Dec 2026).

1. xcry_dec.v is exactly what xcry.yaml gives today (a change to the YAML without regenerating fails here).
2. Every word class of custom-0..3: the RTL legal bit equals the xcrysim rule (isa_def.decode + extension of the
   revision) on rev D and rev E, for all 128 values of ir[31:25] in every (opcode, funct3), plus random words.
3. (XCRY_SLOW=1) Words the hand-written decoder let through now trap ILLEGAL on the chip, at their PC, as xcrysim:
   NOC op 2, custom-1 funct3 2, custom-3, and DMA.ROPE on rev D.
"""
import os
import random
import shutil
import subprocess
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ISA = os.path.dirname(HERE)
RTL = os.path.join(ISA, "rtl")
sys.path.insert(0, ISA)
sys.path.insert(0, RTL)
from xcrysim import isa_def  # noqa: E402
import gen_decoder  # noqa: E402

Y, TABLE = isa_def.load()
REVS = gen_decoder.revisions(Y)


def test_generated_file_is_current():
    with open(gen_decoder.OUT, encoding="utf8") as f:
        assert f.read() == gen_decoder.render(), "run: cd isa/rtl && python3 gen_decoder.py"


def test_revision_index_matches_cosim():
    # cosim_units.py builds rev E with REV = 1 and rev D with the default 0
    assert [(i, n) for i, n, _ in REVS][:2] == [(0, "D"), (1, "E")]


def _words():
    rnd = random.Random(19122026)
    out = []
    for opc in sorted(set(Y["opcodes"].values())):
        for f3 in range(8):
            for top in range(128):
                low = rnd.getrandbits(32) & 0x01FF8F80          # rs2, rs1, rd / s with random contents
                out.append((top << 25) | low | (f3 << 12) | opc)
    for _ in range(4096):                                        # fully random custom words
        out.append((rnd.getrandbits(25) << 7) | rnd.choice(sorted(Y["opcodes"].values())))
    for _ in range(512):                                         # words outside custom-0..3 give legal = 0
        w = rnd.getrandbits(32)
        if (w & 0x7F) not in Y["opcodes"].values():
            out.append(w)
    return out


@pytest.mark.skipif(shutil.which("iverilog") is None, reason="needs Icarus Verilog")
@pytest.mark.parametrize("rev", [n for _, n, _ in REVS])
def test_rtl_legal_bit_matches_xcrysim(rev):
    idx = next(i for i, n, _ in REVS if n == rev)
    words = _words()
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "dec_in.hex"), "w") as f:
        f.write("\n".join(f"{w:08x}" for w in words) + "\n")
    exe = os.path.join(d, "tb")
    subprocess.run(["iverilog", "-g2012", "-o", exe, f"-Ptb_dec.REV={idx}", f"-Ptb_dec.N={len(words)}",
                    os.path.join(RTL, "tb_dec.v"), os.path.join(RTL, "xcry_dec.v")], check=True)
    subprocess.run(["vvp", "-n", exe], cwd=d, check=True, capture_output=True)
    lines = open(os.path.join(d, "dec_out.txt")).read().split()
    assert int(lines[0], 16) == isa_def.isa_csr_value(Y, rev)
    got = [int(x) for x in lines[1:]]
    assert len(got) == len(words)
    bad = [(hex(w), g) for w, g in zip(words, got) if bool(g) != gen_decoder.legal_expected(w, Y, TABLE, rev)]
    assert not bad, bad[:10]
    assert sum(got) > 0


def _word(name, **f):
    return isa_def.encode(TABLE[name], f)


@pytest.mark.skipif(shutil.which("iverilog") is None or not os.environ.get("XCRY_SLOW"),
                    reason="whole-chip RTL: needs Icarus Verilog and XCRY_SLOW=1")
def test_chip_traps_words_the_hand_decoder_passed():
    import cosim_units as CU
    noc_op2 = (2 << 29) | (2 << 12) | Y["opcodes"]["custom-2"]          # NOC class, op 2 unassigned
    vpu_f3_2 = (2 << 12) | Y["opcodes"]["custom-1"]                     # custom-1 funct3 2: no class
    custom3 = Y["opcodes"]["custom-3"]                                   # reserved space
    rope = _word("DMA.ROPE", rs1=1, rs2=4)                              # needs Xcry_Zkvrot
    cases = [(noc_op2, "D"), (vpu_f3_2, "D"), (custom3, "E"), (rope, "D")]
    for w, rev in cases:
        r = CU.chip_case("illegal", {0: f"    .insn 0x{w:08x}\n    wfi\n"}, lambda ch: None, maxc=20000, rev=rev, traps=True)
        assert "TRAP tile 0 code 01 pc 0" in r["notes"], (hex(w), rev, r["notes"])
        assert r["sim_traps"] == r["rtl_traps"] == [(0, 0x01)], (hex(w), rev, r["sim_traps"], r["rtl_traps"])
