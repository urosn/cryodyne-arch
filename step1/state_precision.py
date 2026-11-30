#!/usr/bin/env python3
"""CRYODYNE korak 1c: da li rekurentno stanje moze da se cuva u BF16 ili FP8 umesto u FP32?

Odgovara na otvoreno pitanje Q-002 iz DECISIONS.md. Korak 2a je pokazao da stanje u BF16
diže propusnost scenarija D3 sa ~179 na ~288 tokena/s, vise nego bilo koje povecanje SRAM-a.

Racunanje uvek ide u FP32; meri se samo efekat CUVANJA stanja u nizoj preciznosti: posle
svakog koraka stanje se zaokruzi na ciljni format i tako ide u sledeci korak (kao da je
bilo upisano u memoriju u tom formatu i ponovo procitano).

Deo A  --synthetic : rekurencije Mamba-2, Gated DeltaNet i KDA na STVARNIM dimenzijama iz
                     workloads.yaml, sa kontrolisanim zaboravljanjem (sporo zaboravljanje je
                     najtezi slucaj, jer se greska zaokruzivanja nagomilava). Bez preuzimanja.
                     Meri relativnu gresku izlaza i stanja kroz vreme.
Deo B  --model M   : pravi model (Nemotron-H 8B) u FP32, dekodiranje token po token nad
                     tekstom (teacher forcing); posle svakog koraka stanja u kesu se zaokruze.
                     Meri perpleksiju (PPL) za FP32 / BF16 / FP16 / FP8 stanje.
                     Preuzima ~16 GB; trazi GPU sa >= 40 GB (model u FP32 ~32 GB).

Pokretanje:  python3 state_precision.py --synthetic --out results
             python3 state_precision.py --model nvidia/Nemotron-H-8B-Base-8K --out results
             python3 state_precision.py --synthetic --smoke      (brza proba na CPU-u)
"""
import argparse, inspect, json, math, os, time, traceback
import torch
import torch.nn.functional as F

FORMATS = ["fp32", "bf16", "bf16_sr", "fp16", "fp16_sr", "fp8_e4m3"]


# ---------------------------------------------------------------- zaokruzivanje stanja
def store_round(S, fmt):
    """Vraca S posle upisa u fmt i ponovnog citanja (racuna se dalje u FP32)."""
    if fmt == "fp32":
        return S
    if fmt == "bf16":
        return S.to(torch.bfloat16).float()
    if fmt == "fp16":
        return S.clamp(-65504, 65504).to(torch.float16).float()
    if fmt in ("fp16_sr", "bf16_sr"):
        # stohasticko zaokruzivanje (stochastic rounding): izmedju dva susedna broja formata bira se
        # gornji sa verovatnocom srazmernom blizini - greska je u proseku nula i ne gomila se u istom smeru.
        # NVIDIA Nemotron 3.5 cuva Mamba stanje kao FP16 + stohasticko zaokruzivanje (tehnicki izvestaj).
        dt = torch.float16 if fmt == "fp16_sr" else torch.bfloat16
        x = S.clamp(-65504, 65504) if dt == torch.float16 else S
        r = x.to(dt)
        rf = r.float()
        up = torch.nextafter(r, torch.full_like(r, float("inf"))).float()
        dn = torch.nextafter(r, torch.full_like(r, float("-inf"))).float()
        lo = torch.where(rf > x, dn, rf); hi = torch.where(rf > x, rf, up)
        gap = (hi - lo).clamp_min(1e-45)
        p = ((x - lo) / gap).clamp(0, 1)
        return torch.where(torch.rand_like(x) < p, hi, lo)
    if fmt == "fp8_e4m3":
        if not hasattr(torch, "float8_e4m3fn"):
            raise RuntimeError("torch nema float8_e4m3fn")
        # skaliranje po redu poslednje dimenzije (po glavi i kanalu vrednosti), kao kod blok-formata
        amax = S.abs().amax(dim=-1, keepdim=True).clamp_min(1e-12)
        scale = amax / 448.0
        return (S / scale).to(torch.float8_e4m3fn).float() * scale
    raise ValueError(fmt)


def rel(a, b):
    return ((a - b).norm() / b.norm().clamp_min(1e-30)).item()


# ---------------------------------------------------------------- deo A: sinteticke rekurencije
def decay_profile(n, device, gen):
    """Zaboravljanje po glavi: 1-a log-uniformno izmedju 1e-4 i 1e-1 (od vrlo duge do kratke memorije)."""
    u = torch.rand(n, generator=gen, device=device)
    return 1 - torch.exp(math.log(1e-4) + u * (math.log(1e-1) - math.log(1e-4)))


def run_mamba2(dims, T, fmt, device, seed, checkpoints):
    H, P, N = dims["heads"], dims["head_dim"], dims["state"]
    g = torch.Generator(device=device).manual_seed(seed)
    a_head = decay_profile(H, device, g)                       # zaboravljanje po glavi
    S_ref = torch.zeros(H, P, N, device=device); S = S_ref.clone()
    out, err_y = {}, []
    for t in range(T):
        x = torch.randn(H, P, device=device, generator=g)
        Bm = torch.randn(H, N, device=device, generator=g) / math.sqrt(N)
        Cm = torch.randn(H, N, device=device, generator=g) / math.sqrt(N)
        dt = F.softplus(torch.randn(H, device=device, generator=g) - 2)
        a = a_head ** dt.clamp(0.05, 4)                          # diskretizacija exp(dt*A)
        upd = (dt[:, None, None] * x[:, :, None] * Bm[:, None, :])
        S_ref = S_ref * a[:, None, None] + upd
        S = store_round(S * a[:, None, None] + upd, fmt)
        y_ref = torch.einsum("hpn,hn->hp", S_ref, Cm); y = torch.einsum("hpn,hn->hp", S, Cm)
        err_y.append(rel(y, y_ref))
        if t + 1 in checkpoints:
            out[t + 1] = dict(y_rel_err_mean=sum(err_y) / len(err_y), y_rel_err_last=err_y[-1], state_rel_err=rel(S, S_ref))
    return out


def run_delta(dims, T, fmt, device, seed, checkpoints, per_channel):
    Hv, Dk, Dv = dims["v_heads"], dims["k_dim"], dims["v_dim"]
    g = torch.Generator(device=device).manual_seed(seed)
    base = decay_profile(Hv * (Dk if per_channel else 1), device, g).view(Hv, 1, -1)   # [Hv,1,1] ili [Hv,1,Dk]
    S_ref = torch.zeros(Hv, Dv, Dk, device=device); S = S_ref.clone()
    out, err_y = {}, []
    for t in range(T):
        k = F.normalize(torch.randn(Hv, Dk, device=device, generator=g), dim=-1)
        q = F.normalize(torch.randn(Hv, Dk, device=device, generator=g), dim=-1)
        v = torch.randn(Hv, Dv, device=device, generator=g)
        beta = torch.sigmoid(torch.randn(Hv, device=device, generator=g))[:, None, None]
        jitter = torch.rand(Hv, 1, 1, device=device, generator=g) * 0.5 + 0.75
        a = base ** jitter

        def step(S0):
            S1 = S0 * a
            err = torch.einsum("hvk,hk->hv", S1, k) - v
            return S1 - beta * err[:, :, None] * k[:, None, :]
        S_ref = step(S_ref)
        S = store_round(step(S), fmt)
        y_ref = torch.einsum("hvk,hk->hv", S_ref, q); y = torch.einsum("hvk,hk->hv", S, q)
        err_y.append(rel(y, y_ref))
        if t + 1 in checkpoints:
            out[t + 1] = dict(y_rel_err_mean=sum(err_y) / len(err_y), y_rel_err_last=err_y[-1], state_rel_err=rel(S, S_ref))
    return out


def synthetic(cfg, out_dir, smoke, device, T_override=None):
    import yaml
    cases = []
    for name, md in cfg["models"].items():
        L = md["layers"]
        if "mamba2" in L:
            cases.append((name, "mamba2", md["mamba2"]))
        if "gated_deltanet" in L:
            cases.append((name, "gated_deltanet", md["gated_deltanet"]))
        if "kda" in L:
            k = md["kda"]
            cases.append((name, "kda", dict(v_heads=k["heads"], k_dim=k["head_dim"], v_dim=k["head_dim"])))
    T = T_override or (512 if smoke else 16384)
    checkpoints = {c for c in (512, 2048, 8192, 16384) if c <= T} | {T} if not smoke else {T // 32, T // 8, T // 2, T}
    rows = []
    for model, kind, dims in cases:
        if smoke:   # smanjene dimenzije, samo provera da kod radi
            dims = {k: (max(2, v // 16) if isinstance(v, int) else v) for k, v in dims.items()}
        for fmt in FORMATS:
            t0 = time.time()
            try:
                if kind == "mamba2":
                    res = run_mamba2(dims, T, fmt, device, 1234, checkpoints)
                else:
                    res = run_delta(dims, T, fmt, device, 1234, checkpoints, per_channel=(kind == "kda"))
                for tt, r in sorted(res.items()):
                    rows.append(dict(model=model, layer=kind, format=fmt, tokens=tt, **{k: float("%.3e" % v) for k, v in r.items()}))
                print(f"{model:22} {kind:15} {fmt:9} ok ({time.time() - t0:.1f} s)  "
                      f"greska izlaza na kraju {res[max(res)]['y_rel_err_last']:.2e}")
            except Exception as e:
                rows.append(dict(model=model, layer=kind, format=fmt, tokens=None, error=repr(e)))
                print(f"{model:22} {kind:15} {fmt:9} GRESKA {e!r}")
    path = os.path.join(out_dir, "state_precision_synthetic.json")
    torch.set_num_threads(max(1, os.cpu_count() or 1))
    json.dump(dict(device=str(device), smoke=smoke, T=T, note="racunanje u FP32; meri se samo cuvanje stanja", rows=rows),
              open(path, "w"), indent=1)
    print("zapisano:", path)


# ---------------------------------------------------------------- deo B: pravi model
STATE_ATTRS = ("ssm_states", "recurrent_states", "ssm_state", "recurrent_state")


def _tensors(obj):
    if torch.is_tensor(obj):
        return [obj] if obj.numel() > 0 else []
    if isinstance(obj, dict):
        obj = list(obj.values())
    if isinstance(obj, (list, tuple)):
        return [t for x in obj for t in _tensors(x)]
    return []


def find_state_tensors(cache):
    """Pronalazi tenzore rekurentnog (SSM) stanja u kes objektu, bez oslanjanja na tacnu klasu.
    Radi i sa starim HF kesom (cache.ssm_states) i sa novim (cache.layers[i].recurrent_states kao dict).
    Poziva se posle svakog koraka, jer kes moze da zameni tenzore novim."""
    found = []
    for attr in STATE_ATTRS:
        found += _tensors(getattr(cache, attr, None))
    for layer in getattr(cache, "layers", []) or []:
        for attr in STATE_ATTRS:
            found += _tensors(getattr(layer, attr, None))
    return found


def round_cache_states(cache, fmt):
    ts = find_state_tensors(cache)
    if fmt != "fp32":
        for x in ts:
            x.copy_(store_round(x.float(), fmt).to(x.dtype))
    return len(ts)


def load_text_ids(tok, n_tokens):
    try:
        from datasets import load_dataset
        ds = load_dataset("wikitext", "wikitext-2-raw-v1", split="test")
        text = "\n\n".join(ds["text"]); source = "wikitext-2-raw-v1/test"
    except Exception as e:
        import pydoc, json as _j, argparse as _a, inspect as _i
        text = "\n\n".join(pydoc.getdoc(m) for m in (_j, _a, _i, os, math)) * 8
        source = f"rezerva: dokumentacija Python modula (datasets nedostupan: {e!r})"
    ids = tok(text, return_tensors="pt").input_ids[:, :n_tokens]
    return ids, source


def real_model(model_name, out_dir, prefix, steps, device):
    from transformers import AutoModelForCausalLM, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(model_name, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(model_name, torch_dtype=torch.float32, trust_remote_code=True).to(device).eval()
    ids, source = load_text_ids(tok, prefix + steps + 1)
    ids = ids.to(device)
    sig = inspect.signature(model.forward).parameters
    res = dict(model=model_name, text=source, prefix=prefix, steps=steps, model_dtype="fp32", results={})
    with torch.no_grad():
        # provera putanje: PPL jednim prolazom (bez kesa) za isti opseg tokena
        logits = model(ids[:, : prefix + steps + 1]).logits.float()
        nll_full = F.cross_entropy(logits[0, prefix:prefix + steps], ids[0, prefix + 1:prefix + steps + 1]).item()
        res["ppl_full_forward_fp32"] = math.exp(nll_full)
        del logits
        for fmt in FORMATS:
            t0 = time.time()
            try:
                out = model(ids[:, :prefix], use_cache=True)
                cache = out.past_key_values
                n_states = round_cache_states(cache, fmt)
                if not n_states:
                    raise RuntimeError(f"u kesu {type(cache).__name__} nisu pronadjena SSM stanja; atributi: "
                                       f"{[a for a in dir(cache) if not a.startswith('_')][:40]}")
                nll, last = 0.0, out.logits[:, -1].float()
                for t in range(prefix, prefix + steps):
                    nll += F.cross_entropy(last, ids[:, t]).item()
                    kw = dict(past_key_values=cache, use_cache=True)
                    if "cache_position" in sig:
                        kw["cache_position"] = torch.tensor([t], device=device)
                    out = model(ids[:, t:t + 1], **kw)
                    cache = out.past_key_values
                    round_cache_states(cache, fmt)
                    last = out.logits[:, -1].float()
                ppl = math.exp(nll / steps)
                res["results"][fmt] = dict(ppl=ppl, state_tensors=n_states, seconds=round(time.time() - t0, 1))
                print(f"{fmt:9} PPL {ppl:.4f}  ({n_states} tenzora stanja, {time.time() - t0:.0f} s)")
            except Exception as e:
                res["results"][fmt] = dict(error=repr(e), trace=traceback.format_exc()[-2000:])
                print(f"{fmt:9} GRESKA {e!r}")
    note = ("PPL za fp32 treba da bude blizu ppl_full_forward_fp32 (provera da je dekodiranje sa kesom ispravno). "
            "Odnos PPL(bf16)/PPL(fp32) blizu 1.00 znaci da BF16 stanje cuva tacnost. Obratiti paznju: prvi token "
            "dekodiranja (t = prefix) predvidja se iz prefill-a, pa je uracunat u svim formatima isto.")
    res["note"] = note
    path = os.path.join(out_dir, f"state_precision_{model_name.split('/')[-1]}.json")
    json.dump(res, open(path, "w"), indent=1)
    print("zapisano:", path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--model", default=None)
    ap.add_argument("--workloads", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "workloads.yaml"))
    ap.add_argument("--out", default="results")
    ap.add_argument("--prefix", type=int, default=512)
    ap.add_argument("--steps", type=int, default=2048)
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--T", type=int, default=None, help="duzina sinteticke sekvence (podrazumevano 16384)")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if a.synthetic:
        import yaml
        synthetic(yaml.safe_load(open(a.workloads)), a.out, a.smoke, device, a.T)
    if a.model:
        real_model(a.model, a.out, a.prefix, a.steps, device)


if __name__ == "__main__":
    main()
