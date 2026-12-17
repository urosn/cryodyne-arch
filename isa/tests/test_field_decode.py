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


@pytest.mark.parametrize("v", F.VARIANTS)
def test_field_decode_gemma_dims(v):
    """Gemma 4 E2B globalni sloj: D = 512, rotira se prvih 128 dimenzija (p-RoPE 0,25)."""
    r = F.run(v, 1, nch=2, D=512)
    assert r["ok"] and r["err"] <= 1e-2, r


def test_field_decode_bf16_field():
    r = F.run("V2", 1, nch=2, D=512, dt=F.B16)
    assert r["ok"], r


def test_vpu_rope_makes_the_step_vpu_bound():
    """Q-027: sa običnim RoPE-om (D = 128, rotira se cela glava) korak sa RoPE-om na VPU-u (V2) traje bar 2,5 puta
    duže od istog koraka bez njega (V1); V1 je u granicama čitanja polja iz LPDDR5X (DMA zauzet >= 85 % koraka)."""
    v1, v2 = F.run("V1", 1, check=False), F.run("V2", 1, check=False)
    assert v2["cycles"] > 2.5 * v1["cycles"]
    assert v1["dma_busy"] >= 0.85 * v1["cycles"]


def test_partial_rope_keeps_the_step_near_memory_bound():
    """Q-027: kod Gemma 4 E2B (D = 512, rotira se 128) RoPE na VPU-u produžava korak najviše 1,5 puta,
    a RoPE u DMA (V2Z, gornja granica) najviše 1,2 puta."""
    v1, v2, v2z = (F.run(v, 1, D=512, check=False)["cycles"] for v in ("V1", "V2", "V2Z"))
    assert v2 < 1.5 * v1 and v2z < 1.2 * v1


def test_dma_rope_beats_vpu_rope():
    """0.4.4 (Xcry_Zkvrot): pravi DMA.ROPE (V2R, revizija E) je brži od RoPE-a na VPU-u (V2) i za običan RoPE (D = 128)
    i za p-RoPE 0,25 (D = 512); sa 16 traka za rotaciju (procena) sporiji je od kopije bez rotacije (V2Z)."""
    for D in (128, 512):
        v2, v2z, v2r = (F.run(v, 1, D=D, check=False)["cycles"] for v in ("V2", "V2Z", "V2R"))
        assert v2z <= v2r < v2
