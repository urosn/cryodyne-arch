#!/usr/bin/env python3
"""CRYODYNE korak 1c: roj agenata na stvarnom GPU-u (vLLM), ista mera kao step2/swarm_sim.py.

Svrha: izmeriti stvarnu osnovu konkurenta (RTX PRO 6000, RTX 5090, H100) za glavnu meru Q-010, jer
je ona najveca nepoznanica u K1_REVC.md (racunanje i atencija GPU-a menjaju odnos za +-15-18%).

Svaki agent: zajednicki prefiks od S0 tokena (isti za sve agente, kao isti repozitorijum ili dokument;
opcija --private-prefix daje svakom agentu svoj) -> u svakom krugu dobije "izlaz alata" od NEW tokena,
generise tacno GEN tokena (ignore_eos), pa "ceka alat" U(TOOL_MIN, TOOL_MAX) sekundi. Meri se:
  - odziv (TTFT): od slanja zahteva do prvog tokena, bez prvog kruga (hladan pocetak)
  - trajanje kruga: od slanja do poslednjeg tokena
  - najveci broj agenata sa p95 odziva < 1 s, i sa p95 kruga < 10 s.

Server se pokrece posebno (run_agent_swarm.sh), npr.:
  vllm serve <model> --enable-prefix-caching --kv-cache-dtype fp8 --max-model-len 98304 \
      --speculative-config '{"method": "qwen3_next_mtp", "num_speculative_tokens": 3}'
Ime metode za MTP i ime FP8/NVFP4 modela PROVERITI na dan merenja (vLLM se brzo menja).
Pokretanje klijenta: python3 agent_swarm_vllm.py --url http://localhost:8000 --model <ime> --ns 8,16,32,64
"""
import argparse, asyncio, csv, json, os, random, statistics, time

try:
    import aiohttp
except ImportError:  # pragma: no cover
    raise SystemExit("pip install aiohttp")


def make_text(tok, n, seed):
    """Tekst od tacno n tokena (po tokenizatoru modela), od slucajnih reci."""
    rnd = random.Random(seed)
    words = ["agent", "tool", "result", "file", "function", "value", "error", "line", "test", "data",
             "config", "return", "module", "class", "input", "output", "state", "cache", "token", "model"]
    ids = []
    while len(ids) < n:
        ids += tok.encode(" ".join(rnd.choice(words) + str(rnd.randint(0, 999)) for _ in range(256)),
                          add_special_tokens=False)
    return tok.decode(ids[:n])


async def one_request(session, url, model, prompt, gen):
    body = {"model": model, "prompt": prompt, "max_tokens": gen, "min_tokens": gen, "ignore_eos": True,
            "temperature": 0.0, "stream": True}
    t0 = time.perf_counter(); ttft = None; n = 0
    async with session.post(f"{url}/v1/completions", json=body) as r:
        r.raise_for_status()
        async for raw in r.content:
            line = raw.decode().strip()
            if not line.startswith("data:") or line.endswith("[DONE]"):
                continue
            ch = json.loads(line[5:])
            if ch["choices"][0].get("text"):
                if ttft is None:
                    ttft = time.perf_counter() - t0
                n += 1
    return ttft if ttft is not None else float("nan"), time.perf_counter() - t0


async def agent(i, a, tok, prefix, session, out):
    rnd = random.Random(1000 + i)
    ctx = prefix if not a.private_prefix else make_text(tok, a.s0, 50_000 + i)
    await asyncio.sleep(rnd.uniform(0, 2.0))
    for turn in range(a.turns):
        ctx = ctx + make_text(tok, a.new, 10_000 * i + turn)
        ttft, total = await one_request(session, a.url, a.model, ctx, a.gen)
        if turn > 0:
            out.append((ttft, total))
        ctx = ctx + make_text(tok, a.gen, 900_000 + 10_000 * i + turn)  # odgovor se dopisuje u kontekst
        await asyncio.sleep(rnd.uniform(a.tool_min, a.tool_max))


def p95(x):
    x = sorted(v for v in x if v == v)
    return x[min(len(x) - 1, int(0.95 * len(x)))] if x else float("nan")


async def run_n(n, a, tok, prefix):
    out = []
    conn = aiohttp.TCPConnector(limit=0)
    timeout = aiohttp.ClientTimeout(total=None, sock_read=600)
    async with aiohttp.ClientSession(connector=conn, timeout=timeout) as s:
        t0 = time.perf_counter()
        await asyncio.gather(*(agent(i, a, tok, prefix, s, out) for i in range(n)))
        wall = time.perf_counter() - t0
    ttfts = [x[0] for x in out]; turns = [x[1] for x in out]
    return dict(agents=n, turns_measured=len(out), p50_ttft_s=round(statistics.median(ttfts), 3),
                p95_ttft_s=round(p95(ttfts), 3), p95_turn_s=round(p95(turns), 3),
                tok_s_total=round(n * (a.turns - 1) * a.gen / wall, 1), wall_s=round(wall, 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000"); ap.add_argument("--model", required=True)
    ap.add_argument("--tokenizer", default=None, help="podrazumevano isto kao --model")
    ap.add_argument("--s0", type=int, default=8192); ap.add_argument("--new", type=int, default=2048)
    ap.add_argument("--gen", type=int, default=300); ap.add_argument("--turns", type=int, default=10)
    ap.add_argument("--tool-min", type=float, default=1.0); ap.add_argument("--tool-max", type=float, default=10.0)
    ap.add_argument("--private-prefix", action="store_true", help="svaki agent ima svoj pocetni kontekst")
    ap.add_argument("--ns", default="8,16,32,48,64,96,128")
    ap.add_argument("--out", default="results/agent_swarm.csv"); ap.add_argument("--tag", default="")
    a = ap.parse_args()
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(a.tokenizer or a.model)
    prefix = make_text(tok, a.s0, 7)
    rows = []
    for n in [int(x) for x in a.ns.split(",")]:
        r = asyncio.run(run_n(n, a, tok, prefix)); r.update(s0=a.s0, new=a.new, gen=a.gen, tag=a.tag,
                                                          private_prefix=a.private_prefix)
        rows.append(r); print(r, flush=True)
        if r["p95_ttft_s"] > 5 and r["p95_turn_s"] > 30:
            break   # daleko preko granice, veci N nema smisla
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    new = not os.path.exists(a.out)
    with open(a.out, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        if new:
            w.writeheader()
        w.writerows(rows)
    ok1 = [r["agents"] for r in rows if r["p95_ttft_s"] < 1.0]; ok2 = [r["agents"] for r in rows if r["p95_turn_s"] < 10.0]
    print(f"\nnajvise agenata: p95 odziva < 1 s -> {max(ok1) if ok1 else 0}; p95 kruga < 10 s -> {max(ok2) if ok2 else 0}")


if __name__ == "__main__":
    main()
