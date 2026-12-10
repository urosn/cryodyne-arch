"""xcc: first proof-of-concept compiler pass for Xcry (ISA v0.3).

Scope today: one operator, C = act(A @ W), A in tile SRAM (FP8), W in LPDDR5X (FP8), C in SRAM (BF16),
split by output columns across P tiles, both systolic arrays per tile, double-buffered weights,
accumulator ping-pong and the v0.3 pipelined MX timing. The generator emits plain Xcry assembly that
the same assembler and simulator run; correctness is checked against NumPy in tests.
"""
from .gemm import gen_gemm, run_gemm  # noqa: F401
