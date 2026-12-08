"""Formati brojeva Xcry: konverzija u/iz bajtova u SRAM-u.

Sve racunanje u simulatoru ide u FP32 (numpy float32); ovde je samo pakovanje.
Zaokruzivanje je RNE (ml_dtypes), prekoracenje daje zasicenje na najvecu vrednost.
"""
import numpy as np
import ml_dtypes as md

FP32, BF16, FP16, FP8E4M3, FP8E5M2, MXFP4, NVFP4, INT8, U32 = range(9)
NAMES = {FP32: "FP32", BF16: "BF16", FP16: "FP16", FP8E4M3: "FP8E4M3", FP8E5M2: "FP8E5M2",
         MXFP4: "MXFP4", NVFP4: "NVFP4", INT8: "INT8", U32: "U32"}
BITS = {FP32: 32, BF16: 16, FP16: 16, FP8E4M3: 8, FP8E5M2: 8, MXFP4: 4, NVFP4: 4, INT8: 8, U32: 32}
BLOCK = {MXFP4: 32, NVFP4: 16}
_NP = {FP32: np.float32, BF16: md.bfloat16, FP16: np.float16, FP8E4M3: md.float8_e4m3fn,
       FP8E5M2: md.float8_e5m2, INT8: np.int8, U32: np.uint32}
_MAX = {BF16: float(md.finfo(md.bfloat16).max), FP16: 65504.0, FP8E4M3: 448.0, FP8E5M2: 57344.0}


def is_packed(dt):
    return dt in BLOCK


def elem_bytes(dt):
    return BITS[dt] / 8


def quantize(x, dt):
    """float32 niz -> niz u tipu dt (numpy dtype), sa zasicenjem."""
    x = np.asarray(x, dtype=np.float32)
    if dt == FP32:
        return x.copy()
    if dt == INT8:
        return np.clip(np.rint(x), -128, 127).astype(np.int8)
    if dt == U32:
        return np.clip(np.rint(x), 0, 2**32 - 1).astype(np.uint32)
    m = _MAX[dt]
    y = np.where(np.isnan(x), x, np.clip(x, -m, m))
    return y.astype(_NP[dt])


def round_to(x, dt):
    """Vrednost posle zapisa u dt i ponovnog citanja (za referentne proracune)."""
    if is_packed(dt):
        flat = np.asarray(x, np.float32).reshape(-1)
        b, s = pack_fp4(flat, dt)
        return unpack_fp4(b, s, flat.size, dt).reshape(np.shape(x))
    return quantize(x, dt).astype(np.float32)


def to_bytes(x, dt):
    return quantize(x, dt).tobytes()


def from_bytes(buf, dt, n):
    a = np.frombuffer(bytes(buf), dtype=_NP[dt], count=n)
    return a.astype(np.float32)


# ---------- cetvorobitni formati sa blok-skalom ----------
_E2M1 = np.array([0, 0.5, 1, 1.5, 2, 3, 4, 6], np.float32)


def _fp4_codes(v):
    """float32 (vec skalirano) -> kodovi E2M1 (4 bita), RNE na mrezi vrednosti."""
    s = np.signbit(v)
    a = np.minimum(np.abs(v), 6.0)
    c = md.float4_e2m1fn
    code = np.frombuffer(a.astype(c).tobytes(), np.uint8) & 0x7
    return (code | (s.astype(np.uint8) << 3)).astype(np.uint8)


def _fp4_vals(codes):
    v = _E2M1[codes & 7]
    return np.where(codes & 8, -v, v).astype(np.float32)


def pack_fp4(flat, dt):
    """Vraca (bajtovi elemenata, bajtovi skala). flat: float32, duzina deljiva blokom."""
    blk = BLOCK[dt]
    x = np.asarray(flat, np.float32).reshape(-1, blk)
    amax = np.max(np.abs(x), axis=1)
    if dt == MXFP4:
        # skala E8M0: stepen dvojke, najveci element postaje <= 6 (OCP MX v1.0)
        e = np.where(amax > 0, np.floor(np.log2(np.maximum(amax, 1e-38))) - 2, -127)
        e = np.clip(e, -127, 127)
        scale = np.exp2(e).astype(np.float32)
        sbytes = (e + 127).astype(np.uint8).tobytes()
    else:
        scale = quantize(amax / 6.0, FP8E4M3).astype(np.float32)
        sbytes = quantize(amax / 6.0, FP8E4M3).tobytes()
    safe = np.where(scale > 0, scale, 1.0)[:, None]
    codes = _fp4_codes((x / safe).reshape(-1))
    lo, hi = codes[0::2], codes[1::2]
    return (lo | (hi << 4)).astype(np.uint8).tobytes(), sbytes


def unpack_fp4(ebytes, sbytes, n, dt):
    blk = BLOCK[dt]
    b = np.frombuffer(bytes(ebytes), np.uint8, count=(n + 1) // 2)
    codes = np.empty(b.size * 2, np.uint8)
    codes[0::2], codes[1::2] = b & 0xF, b >> 4
    vals = _fp4_vals(codes[:n]).reshape(-1, blk)
    sb = np.frombuffer(bytes(sbytes), np.uint8, count=n // blk)
    if dt == MXFP4:
        scale = np.exp2(sb.astype(np.float32) - 127)
    else:
        scale = sb.view(md.float8_e4m3fn).astype(np.float32)
    return (vals * scale[:, None]).reshape(-1).astype(np.float32)


# ---------- aktivacije (isto u MX.ST epilogu i u VPU) ----------
def silu(x):
    x = np.asarray(x, np.float32)
    return (x / (1.0 + np.exp(-x))).astype(np.float32)


def gelu(x):
    x = np.asarray(x, np.float32)
    return (0.5 * x * (1 + np.tanh(0.7978845608 * (x + 0.044715 * x ** 3)))).astype(np.float32)


ACT = {0: lambda x: x, 1: silu, 2: gelu, 3: lambda x: np.maximum(x, 0).astype(np.float32)}
