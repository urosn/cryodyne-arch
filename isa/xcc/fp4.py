"""0.3.8 (task 46, D-014): FP4 weights for K1.

K1 runs FP4 x FP4 at twice the FP8 rate only for MXFP4 (blocks of 32, E8M0 power-of-two scales) and wants FP4
weights stored N x K with the scale blocks along K (D-013, MX.LDW with layout T). Checkpoints often come in NVFP4
(blocks of 16, E4M3 scales). This pass converts them offline: dequantise NVFP4, requantise to MXFP4 along K.
Activations are quantised on the chip by VQUANT.MX4.

    W_mx, info = nv4_to_mx4(codes, scales, N, K)    # from NVFP4 bytes (N x K, as in the checkpoint)
    e, s = pack_weight(W, fp.MXFP4)                  # N x K float -> element bytes + scale bytes for MX.LDW (T)
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from xcrysim import fp  # noqa: E402


def pack_weight(W_nk, dt=fp.MXFP4):
    """W as N x K (PyTorch Linear.weight). Returns (element bytes, row-major N rows of K / 2 bytes; scale bytes)."""
    W_nk = np.ascontiguousarray(np.asarray(W_nk, np.float32))
    return fp.pack_fp4(W_nk.reshape(-1), dt)


def nv4_to_mx4(ebytes, sbytes, N, K):
    """NVFP4 checkpoint tensor (N x K, blocks of 16 along K) -> MXFP4 values (N x K, blocks of 32 along K).
    Returns (W_mx as float32 N x K, dict with the relative errors against the NVFP4 values)."""
    W_nv = fp.unpack_fp4(ebytes, sbytes, N * K, fp.NVFP4).reshape(N, K)
    W_mx = fp.round_to(W_nv, fp.MXFP4).reshape(N, K)
    nrm = float(np.linalg.norm(W_nv)) or 1.0
    return W_mx, dict(rel_fro=float(np.linalg.norm(W_mx - W_nv)) / nrm,
                      rel_max=float(np.max(np.abs(W_mx - W_nv))) / (float(np.max(np.abs(W_nv))) or 1.0))


def compare(W, seed=0):
    """Quantisation error of one weight tensor (N x K floats): NVFP4, MXFP4, and NVFP4 converted to MXFP4."""
    W = np.asarray(W, np.float32)
    N, K = W.shape
    nrm = float(np.linalg.norm(W))
    nv = fp.round_to(W, fp.NVFP4)
    mx = fp.round_to(W, fp.MXFP4)
    e, s = fp.pack_fp4(W.reshape(-1), fp.NVFP4)
    conv, _ = nv4_to_mx4(e, s, N, K)
    return {k: float(np.linalg.norm(v - W)) / nrm for k, v in (("nvfp4", nv), ("mxfp4", mx), ("nvfp4_to_mxfp4", conv))}


if __name__ == "__main__":
    rng = np.random.default_rng(0)
    W = rng.standard_normal((512, 2048)).astype(np.float32) * 0.02
    W[:, rng.integers(0, 2048, 16)] *= 8                     # a few outlier input channels, as in LLM weights
    print(compare(W))
