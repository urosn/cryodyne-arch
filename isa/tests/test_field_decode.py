"""Q-027: korak dekodiranja globalnog sloja nad poljem fiksne veličine (examples/field_decode.py)."""
import os
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "examples"))
import field_decode as F                 # noqa: E402


@pytest.mark.parametrize("v", F.VARIANTS)
def test_field_decode_matches_reference(v):
    """Izlaz atencije (bias = log mase, online softmax) i spajanje novog tokena se slažu sa NumPy referencom."""
    r = F.run(v, 2, nch=4)
    assert r["ok"] and r["err"] <= 1e-2, r


def test_mass_bias_changes_the_output():
    """Kontrola da provera nije prazna: bez log(mase) referenca se primetno razlikuje od izlaza čipa."""
    rng = np.random.default_rng(27)
    a = F.make_agent(rng, 4)
    inv = 10000.0 ** (-np.arange(64) / 64)
    qc, qs = np.cos(1071 * inv).astype(np.float32), np.sin(1071 * inv).astype(np.float32)
    out, _ = F.reference("V0", a, None, None, qc, qs, 4)
    a1 = dict(a, mass=np.ones_like(a["mass"]))
    out1, _ = F.reference("V0", a1, None, None, qc, qs, 4)
    assert np.max(np.abs(out - out1)) / np.max(np.abs(out)) > 0.05


def test_vpu_rope_makes_the_step_vpu_bound():
    """Q-027: RoPE ključeva na VPU-u (V2) traje bar 3 puta duže od istog koraka bez njega (V1),
    a V1 je u granicama čitanja polja iz LPDDR5X (DMA zauzet >= 85 % koraka)."""
    v1, v2 = F.run("V1", 1, check=False), F.run("V2", 1, check=False)
    assert v2["cycles"] > 3 * v1["cycles"]
    assert v1["dma_busy"] >= 0.85 * v1["cycles"]
