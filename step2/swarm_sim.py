#!/usr/bin/env python3
"""CRYODYNE korak 2a-swarm: simulacija mnogo agenata na jednom uredjaju (swarm), sa cekanjem na alate.

Svaki agent radi u krugovima: dobije izlaz alata (NEW tokena) -> obrada novih tokena (prefill, uz
pamcenje stanja) -> generise GEN tokena -> poziva alat i ceka TOOL_MIN..TOOL_MAX sekundi -> ponovo.
Kontekst agenta raste svaki krug.

Uredjaj u svakom koraku: (1) obradi nove tokene agenata koji su upravo dobili izlaz alata,
(2) uradi jedan korak dekodiranja za sve agente koji generisu. Trajanje koraka racuna model iz
koraka 2a (arch_model.eval_scenario) za trenutni broj agenata koji generisu i njihov prosecan kontekst.

Memorija: na uredjaju su tezine + snimci (stanje + KV) agenata koji su "na kartici". Kada memorije
nema, snimci agenata koji cekaju alat se izbacuju u RAM racunara (najduze neaktivni prvi), a agent
kome stigne izlaz alata mora prvo da se vrati (swap-in) preko PCIe veze. PCIe veza je jedna i radi
redom. Mac Studio nema odvojen RAM (objedinjena memorija), pa kada memorija nema, agent ceka.

Meri se (bez prvog kruga, koji je hladan pocetak): odziv po krugu (od stizanja izlaza alata do prvog novog tokena), p50 i p95, ukupna brzina,
i najveci broj agenata za koji je p95 odziva ispod 1 s. SVE vrednosti za PCIe i fiksne troskove
premestanja su pretpostavke. Pokretanje: python3 swarm_sim.py
"""
import csv, os, random, sys
from functools import lru_cache
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import arch_model as am  # noqa: E402
from agent_cache_model import prefill_time  # noqa: E402

MODEL, FMT = "qwen3_next_80b_a3b", "mxfp4"
S0, NEW, GEN, TURNS = 8192, 2048, 300, 10
TOOL_MIN, TOOL_MAX = 1.0, 10.0
SIM_LIMIT_S = 400.0
SEED = 7

# Mere za vise agenata (v2). Svaka mera vazi za SVE uredjaje jednako, jer postoji i u softveru za GPU
# (vLLM/SGLang/FlashInfer/ReplaySSM). Jedina razlika po uredjaju ostaje fiksni trosak premestanja (swap_fix).
OPT = dict(kv_bits=16,      # 16 = BF16, 8 = FP8, 4.5 = NVFP4 (blok 16 + FP8 skala)
           state_bits=16,   # FP16 stanje (Q-002; NVIDIA Nemotron 3.5: FP16 + stohasticko zaokruzivanje)
           share=False,     # zajednicki prefiks S0 cuva se jednom i cita jednom po koraku (kaskadna atencija)
           share_frac=1.0,  # dec 2026 (prefix_share.py): koji deo S0 je zajednicki svim agentima; ostatak je privatan
           share_tok=0,     # dec 2026: ako > 0, zajednicki deo je min(S0, share_tok) tokena (npr. 3072 iz tragova Mooncake)
           mtp_draft=0,     # broj predlozenih tokena po koraku (0 = bez spekulativnog dekodiranja)
           mtp_accept=1.0,  # prosecno emitovanih tokena po koraku po agentu (ukljucuje i bonus token)
           prefetch=0.0,    # vracanje na karticu toliko sekundi pre nego sto stigne izlaz alata (nagovestaj)
           topk=0,          # retka atencija (kao DeepSeek DSA): svaki upit gleda topk tokena; 0 = puna atencija
           idx_cost=0.125,  # trosak indeksera po paru (upit, token) u odnosu na punu atenciju (pretpostavka)
           k1_attn_eff=None,  # samo K1: efikasnost atencije u obradi ulaza (osnova 0.5) - bolji tok podataka
           k1_mm_scale=1.0,   # samo K1: vise matricnog racunanja (npr. 1.5 = +50% MAC jedinica)
           gpu_attn_eff=None,  # provera postenja: i GPU/Mac dobijaju bolju atenciju u obradi ulaza
           fuse=False,        # spajanje: obrada ulaza svih agenata iz istog koraka i dekodiranje u JEDNOM
                              # prolazu tezina (chunked prefill + batching) - softver, vazi za sve uredjaje
           measured=False,    # izmerene efikasnosti (step4/attn_tile_model.py): MoE GEMM 0.53 za jednog agenta,
                              # 0.85 za dva i vise; K1 atencija u dekodiranju 0.85 * 8q/64 (ograniceno memorijom)
           mm_eff=None,       # zamena za defaults.mm_eff (analiza osetljivosti)
           k1_fp4x2=False,    # K1: MAC niz radi FP4 x FP4 dvostrukom brzinom (aktivacije u NVFP4/MXFP4 pri GEMM-u)
           gpu_fp4x2=False,   # GPU: isto (Blackwell to ima: FP4 2015 prema FP8 1008 TFLOPS)
           k1_rec_pf=None,    # K1: rekurencija u obradi ulaza = k1_rec_pf * rec FLOP / mm (None = 3 / 0.3 = 10, pretpostavka);
                              # ISA 0.3.1 izmereno u xcrysim (isa/xcc/gdn_prefill.py): 8.3; 0.3.3 (D-010, 3 prolaza): 10.3
           pf_batch_tokens=0,  # ISA 0.3.3 (task 16): najvise tokena obrade ulaza u jednom spojenom prolazu (0 = bez granice)
           pf_policy="fixed",  # 0.3.5 (D-012, task 25): "adaptive" = granica pf_cap_tokens samo kada neki agent donosi
                               # >= pf_long_tokens novih tokena ili kada je poslednji korak dekodiranja duzi od pf_step_target_s
           pf_cap_tokens=2048, pf_long_tokens=2048, pf_step_target_s=0.05,
           k1_rec_pf_fit=None,  # 0.3.6 (task 35): (c, k): faktor = c + k / T po prefill-u od T tokena, izmereno
                                # u xcrysim (glava iz LPDDR5X, D-010, podeseno): 13.7 / 11.9 / 11.0 pri 256 / 512 / 1024
           k1_sparse=1.0,      # poluge po vatu (dec 2026): 2:4 retke tezine na K1, ubrzanje GEMM-a tezina (npr. 1.6); 1.0 = iskljuceno
           gpu_sparse=1.0,     # isto za GPU (Blackwell ima 2:4 retke tenzore)
           k1_vec_scale=1.0,
           k1_vec_overlap=False, gpu_vec_overlap=False,  # dec 2026: rekurencija u dekodiranju na VPU tece PARALELNO sa
                                                         # nizovima (max umesto zbira); False = kao do sada (zbir)   # dec 2026 (use_compute.py): K1 vektorska jedinica (VPU) toliko puta jaca; 1.0 = kao u ISA 0.4
           sparse_wbytes=0.75)  # udeo bajtova tezina eksperata pri 2:4 (FP4 vrednosti + metapodaci), pretpostavka

# uredjaj: varijanta iz variants.yaml, PCIe (GB/s efektivno), fiksni trosak premestanja (s), ima_li_RAM_izbacivanje
DEVICES = {
    "K1-22 Duo 128 GB": ("K1_22_Duo", None, 25.0, 0.001, True),     # PCIe Gen4 x16; hardverski upravljac stanja (assumption)
    "K1-16 Duo 256 GB": ("K1_16_Duo", None, 50.0, 0.001, True),     # PCIe Gen5 x16 (assumption)
    "K1-16C Duo 256 GB": ("K1_16C_Duo", None, 50.0, 0.001, True),   # rev C kandidat 480 TF po cipu
    "K1-16C-640 Duo 256 GB": ("K1_16C_640", None, 50.0, 0.001, True),  # istrazivanje: 640 TF po cipu
    "RTX PRO 6000 96 GB": ("rtx_pro_6000", None, 50.0, 0.005, True), # PCIe Gen5 x16; softversko premestanje (assumption)
    "Mac M5 Ultra 256 GB": ("mac_m5_ultra", 256, 0.0, 0.0, False),   # objedinjena memorija, bez izbacivanja
}

CFG = yaml.safe_load(open(os.path.join(HERE, "..", "step0", "workloads.yaml")))
VC = yaml.safe_load(open(os.path.join(HERE, "variants.yaml")))
ALLV = dict(VC["variants"]); ALLV.update(VC["references"])
D = VC["defaults"]
MD = CFG["models"][MODEL]
MX = am.model_extra(MD)
WEIGHTS_GB = (MX["body_total"] * CFG["formats"][FMT] + MX["emb"] * CFG["embedding_bits"]) / 8 / 1e9


def set_model(name, fmt=None):
    """Promena modela roja (dec 2026, model_size.py). Posle poziva obavezno isprazniti keseve (revc_sensitivity.clear)."""
    global MODEL, FMT, MD, MX, WEIGHTS_GB
    MODEL, FMT = name, fmt or FMT
    MD = CFG["models"][MODEL]
    MX = am.model_extra(MD)
    WEIGHTS_GB = (MX["body_total"] * CFG["formats"][FMT] + MX["emb"] * CFG["embedding_bits"]) / 8 / 1e9


def state_gb():
    return MX["state_per_seq"] * OPT["state_bits"] / 8 / 1e9


def kv_gb_tok():
    return MX["kv_per_tok"] * OPT["kv_bits"] / 8 / 1e9


def snap_gb(ctx):
    """Snimak jednog agenta koji je samo njegov (bez deljenog prefiksa, ako se deli)."""
    own = ctx - shared_tok(OPT)
    return state_gb() + kv_gb_tok() * own


def shared_tok(o):
    """Broj tokena pocetnog konteksta koje dele svi agenti (0 bez deljenja)."""
    if not o["share"]:
        return 0.0
    return min(S0, o["share_tok"]) if o.get("share_tok") else S0 * o.get("share_frac", 1.0)


def shared_gb():
    """Deljeni prefiks: KV za deljeni deo S0 + jedan snimak stanja na granici prefiksa, cuva se jednom."""
    return (kv_gb_tok() * shared_tok(OPT) + state_gb()) if OPT["share"] else 0.0


def _v(vname, mem):
    v = dict(ALLV[vname])
    if mem:
        v["dram_gb"] = mem / v.get("chips", 1)
    return v


@lru_cache(maxsize=None)
def step_s(vname, mem, batch, ctx_bucket, okey):
    """Jedan korak dekodiranja za batch agenata. Model prvog reda, iste konstante kao arch_model.eval_scenario,
    prosiren za: format KV-a, deljeni prefiks (cita se jednom) i spekulativno dekodiranje (MTP)."""
    o = dict(okey)
    v = _v(vname, mem); chips = v.get("chips", 1); link = 0.9 if chips > 1 else 1.0
    bw = v["dram_gbs"] * 1e9 * chips * D["dram_eff"] * link
    mm = v["mm_tflops"] * 1e12 * chips * link * (o["k1_mm_scale"] if vname.startswith("K1") else 1.0)
    vec = v["vec_tflops"] * 1e12 * chips * link
    rec_eff = D["rec_eff_unit"] if v["rec_unit"] else D["rec_eff_generic"]
    q = 1 + o["mtp_draft"]                       # tokena koji se proveravaju po agentu u jednom prolazu
    Bt = batch * q
    ue = am.unique_experts(MX["moe"], Bt) if MX["moe"] else 0
    w_params = MX["non_expert_active"] + (MX["moe_layers"] * ue * MX["expert_p"] if MX["moe"] else 0)
    w_bytes = w_params * CFG["formats"][FMT] / 8 + MX["lm_head"] * CFG["embedding_bits"] / 8
    sh = shared_tok(o)
    ctx_kv = ctx_bucket - sh + sh / batch
    kv_bytes = MX["kv_per_tok"] * o["kv_bits"] / 8 * batch * ctx_kv     # KV se cita jednom za sve q tokena
    att_ctx = ctx_bucket
    if o["topk"]:   # cita se samo izabranih topk tokena + kljucevi indeksera (~1/16 KV, pretpostavka)
        kv_bytes = MX["kv_per_tok"] * o["kv_bits"] / 8 * batch * (min(o["topk"], ctx_bucket) + ctx_kv / 16)
        att_ctx = min(o["topk"], ctx_bucket) + ctx_bucket * o["idx_cost"]
    st_bytes = 2 * MX["state_per_seq"] * o["state_bits"] / 8 * batch   # odlozen upis: jedno citanje + jedan upis
    act = MX["non_expert_active"] + (MX["moe_layers"] * MX["moe"]["active"] * MX["expert_p"] if MX["moe"] else 0) + MX["lm_head"]
    t_mem = (w_bytes + kv_bytes + st_bytes) / bw
    t_mm = 2 * act * Bt / (mm * D["mm_eff"])
    t_att = MX["att_per_ctx"] * att_ctx * Bt / (mm * D["attn_eff"])
    t_rec = MX["rec_per_tok"] * Bt * (2 if q > 1 else 1) / (vec * rec_eff)   # ponavljanje prihvacenih azuriranja
    t_ovh = MX["n_layers"] * v["layer_overhead_us"] * 1e-6
    t = max(t_mem, t_mm, t_att, t_rec) + t_ovh
    # MTP glava: jedan sloj po predlozenom tokenu, redom (pretpostavka: ~1/n_layers glavnog prolaza + fiksni trosak)
    t += o["mtp_draft"] * (t / MX["n_layers"] + v["layer_overhead_us"] * 1e-6)
    return t


@lru_cache(maxsize=None)
def prefill_s(vname, mem, T, ctx_bucket, okey):
    """Obrada T novih tokena uz postojeci kontekst. Isti model kao agent_cache_model.prefill_time,
    prosiren za retku atenciju i za K1 skale (efikasnost atencije, kolicina MAC jedinica)."""
    o = dict(okey); v = _v(vname, mem); cfg = dict(CFG); cfg["kv_bits"] = o["kv_bits"]
    k1 = vname.startswith("K1")
    if o["topk"] == 0 and not (k1 and (o["k1_attn_eff"] or o["k1_mm_scale"] != 1.0)) and not (not k1 and o["gpu_attn_eff"]):
        return prefill_time(MX, cfg, v, D, MD, FMT, T, ctx_bucket)
    chips = v.get("chips", 1); link = 0.9 if chips > 1 else 1.0
    bw = v["dram_gbs"] * 1e9 * chips * D["dram_eff"] * link
    mm = v["mm_tflops"] * 1e12 * chips * link * (o["k1_mm_scale"] if k1 else 1.0)
    ae = (o["k1_attn_eff"] or 0.5) if k1 else (o["gpu_attn_eff"] or 0.5)
    act = MX["non_expert_active"] + (MX["moe_layers"] * MX["moe"]["active"] * MX["expert_p"] if MX["moe"] else 0) + MX["lm_head"]
    w_all = (MX["body_total"] * CFG["formats"][FMT] + MX["emb"] * CFG["embedding_bits"]) / 8
    kv_read = MX["kv_per_tok"] * o["kv_bits"] / 8 * ctx_bucket
    pairs = T * (ctx_bucket + T / 2)
    if o["topk"]:
        pairs = T * min(o["topk"], ctx_bucket + T / 2) + T * (ctx_bucket + T / 2) * o["idx_cost"]
    t_mm = 2 * act * T / (mm * D["mm_eff"])
    t_att = MX["att_per_ctx"] * pairs / (mm * ae)
    t_rec = MX["rec_per_tok"] * T * _rec_pf(o, k1, T) / mm
    return max((w_all + kv_read) / bw, t_mm + t_att + t_rec) + MX["n_layers"] * v["layer_overhead_us"] * 4e-6


def _rates(vname, mem, o):
    v = _v(vname, mem); chips = v.get("chips", 1); link = 0.9 if chips > 1 else 1.0
    k1 = vname.startswith("K1")
    bw = v["dram_gbs"] * 1e9 * chips * D["dram_eff"] * link
    mm = v["mm_tflops"] * 1e12 * chips * link * (o["k1_mm_scale"] if k1 else 1.0)
    vec = v["vec_tflops"] * 1e12 * chips * link * (o.get("k1_vec_scale", 1.0) if k1 else 1.0)
    return v, k1, bw, mm, vec


def _mm_eff(o, n_agents_in_pass):
    if o["mm_eff"]:
        return o["mm_eff"]
    if o["measured"]:
        return 0.53 if n_agents_in_pass <= 1 else 0.85
    return D["mm_eff"]


def _rec_pf(o, k1, T):
    """Recurrent prefill factor (array time per recurrent FLOP at the FP8 peak) for a prefill of T tokens."""
    if k1 and o.get("k1_rec_pf_fit"):
        c, k = o["k1_rec_pf_fit"]
        return c + k / max(T, 64)
    return o["k1_rec_pf"] if (k1 and o["k1_rec_pf"]) else 3 / 0.3


@lru_cache(maxsize=None)
def iter_s(vname, mem, pf_items, n_gen, ctx_gen, okey):
    """Jedan korak uredjaja kada je fuse=True: obrada ulaza (pf_items = ((T, ctx), ...)) i jedan korak
    dekodiranja za n_gen agenata dele jedan prolaz tezina. Vreme = max(memorija, racunanje) + fiksni trosak."""
    return iter_parts(vname, mem, pf_items, n_gen, ctx_gen, okey)["t"]


@lru_cache(maxsize=None)
def iter_parts(vname, mem, pf_items, n_gen, ctx_gen, okey):
    """Isto kao iter_s, ali vraca i delove (dec 2026, step2/phase_util.py): t_mem, t_cmp, fiksni trosak, MTP glava,
    i deo racunanja po vrsti posla (GEMM, atencija, rekurencija)."""
    o = dict(okey); v, k1, bw, mm, vec = _rates(vname, mem, o)
    ae_pf = ((o["k1_attn_eff"] or 0.5) if k1 else (o["gpu_attn_eff"] or 0.5))
    rec_eff = D["rec_eff_unit"] if v["rec_unit"] else D["rec_eff_generic"]
    act = MX["non_expert_active"] + (MX["moe_layers"] * MX["moe"]["active"] * MX["expert_p"] if MX["moe"] else 0) + MX["lm_head"]
    q = 1 + o["mtp_draft"]; Bt = n_gen * q
    tok_pf = sum(T for T, _ in pf_items)
    # tezine: unija eksperata za sve tokene u prolazu
    ntok = Bt + tok_pf
    sp = o.get("k1_sparse", 1.0) if k1 else o.get("gpu_sparse", 1.0)
    wb = o.get("sparse_wbytes", 0.75) if sp > 1.0 else 1.0
    if MX["moe"]:
        ue = am.unique_experts(MX["moe"], max(1, ntok))
        w_bytes = (MX["non_expert_active"] + MX["moe_layers"] * ue * MX["expert_p"]) * CFG["formats"][FMT] / 8 * wb + MX["lm_head"] * CFG["embedding_bits"] / 8
    else:
        w_bytes = MX["non_expert_active"] * CFG["formats"][FMT] / 8
    kvt = MX["kv_per_tok"] * o["kv_bits"] / 8
    kv = 0.0; f_att_pf = 0.0
    for T, ctx in pf_items:
        kv += kvt * ctx
        pairs = T * (ctx + T / 2)
        if o["topk"]:
            pairs = T * min(o["topk"], ctx + T / 2) + T * (ctx + T / 2) * o["idx_cost"]
        f_att_pf += MX["att_per_ctx"] * pairs
    st = 0.0; f_att_dec = 0.0
    if n_gen:
        sh = shared_tok(o)
        ctx_kv = ctx_gen - sh + sh / n_gen
        att_ctx = ctx_gen
        if o["topk"]:
            kv += kvt * n_gen * (min(o["topk"], ctx_gen) + ctx_kv / 16)
            att_ctx = min(o["topk"], ctx_gen) + ctx_gen * o["idx_cost"]
        else:
            kv += kvt * n_gen * ctx_kv
        st = 2 * MX["state_per_seq"] * o["state_bits"] / 8 * n_gen
        f_att_dec = MX["att_per_ctx"] * att_ctx * Bt
    ae_dec = (0.85 * min(1.0, 8 * q / 64) if (k1 and o["measured"]) else D["attn_eff"])
    n_pass = len(pf_items) + (1 if n_gen else 0)
    t_mem = (w_bytes + kv + st) / bw
    fp4 = 2.0 if ((k1 and o["k1_fp4x2"]) or (not k1 and vname.startswith("rtx") and o["gpu_fp4x2"])) else 1.0
    c_gemm = 2 * act * ntok / (mm * fp4 * sp * _mm_eff(o, n_pass))
    c_att = f_att_pf / (mm * ae_pf) + (f_att_dec / (mm * ae_dec) if n_gen else 0)
    c_rec_pf = MX["rec_per_tok"] * sum(T_ * _rec_pf(o, k1, T_) for T_, _ in pf_items) / mm      # nizovi (chunked)
    c_rec_dec = MX["rec_per_tok"] * Bt * (2 if q > 1 else 1) / (vec * rec_eff)                   # VPU, token po token
    c_rec = c_rec_pf + c_rec_dec
    ovl = o.get("k1_vec_overlap") if k1 else o.get("gpu_vec_overlap")
    t_cmp = max(c_gemm + c_att + c_rec_pf, c_rec_dec) if ovl else c_gemm + c_att + c_rec
    ovh = MX["n_layers"] * v["layer_overhead_us"] * 1e-6 * (4 if pf_items else 1)
    t = max(t_mem, t_cmp) + ovh
    mtp = 0.0
    if n_gen:
        mtp = o["mtp_draft"] * (t / MX["n_layers"] + v["layer_overhead_us"] * 1e-6)
        t += mtp
    return dict(t=t, t_mem=t_mem, t_cmp=t_cmp, ovh=ovh, mtp=mtp, c_gemm=c_gemm, c_att=c_att, c_rec=c_rec,
                c_rec_pf=c_rec_pf, c_rec_dec=c_rec_dec,
                w_bytes=w_bytes, kv_bytes=kv, st_bytes=st, tok_pf=tok_pf, n_gen=n_gen)


def simulate(dev, n_agents):
    vname, mem, pcie, swap_fix, can_offload = DEVICES[dev]
    v = ALLV[vname]
    cap = (mem or v["dram_gb"] * v.get("chips", 1)) * 0.9 - WEIGHTS_GB - shared_gb()
    okey = tuple(sorted(OPT.items()))
    rnd = random.Random(SEED)
    # stanje agenta: phase in {"tool","need_prefill","gen","done"}
    ag = [dict(ctx=S0, phase="need_prefill", t_ready=rnd.uniform(0, 2.0), gen_left=GEN, turns=0,
               resident=False, last_active=0.0, t_arrive=None) for _ in range(n_agents)]
    for a in ag:
        a["t_arrive"] = a["t_ready"]
    t = 0.0; link_free = 0.0; used = 0.0; peak = 0.0
    ttft = []; turn_t = []; tokens = 0
    last_gen_dt = 0.0     # 0.3.5: trajanje poslednjeg koraka u kome se dekodiralo (za pf_policy "adaptive")
    while t < SIM_LIMIT_S and any(a["phase"] != "done" for a in ag):
        # agenti kojima je stigao izlaz alata
        for a in ag:
            if a["phase"] == "tool" and a["t_ready"] <= t:
                a["phase"] = "need_prefill"; a["t_arrive"] = a["t_ready"]; a["ctx"] += NEW
        # vracanje na karticu (swap-in) agenata koji treba da rade
        waiting = sorted([a for a in ag if not a["resident"] and (a["phase"] in ("need_prefill", "gen") or
                          (OPT["prefetch"] > 0 and a["phase"] == "tool" and a["t_ready"] - t <= OPT["prefetch"]))],
                         key=lambda a: a["t_arrive"] if a["phase"] != "tool" else a["t_ready"])
        for a in waiting:
            need = snap_gb(a["ctx"])
            if used + need > cap:
                if not can_offload:
                    continue
                victims = sorted([b for b in ag if b["resident"] and (b["phase"] == "done" or (b["phase"] == "tool"
                                  and not (OPT["prefetch"] > 0 and b["t_ready"] - t <= OPT["prefetch"])))],
                                 key=lambda b: b["last_active"])
                for b in victims:
                    if used + need <= cap:
                        break
                    sz = snap_gb(b["ctx"]); b["resident"] = False; used -= sz; b["evicted"] = True
                    if b["phase"] == "tool":   # izbacivanje u RAM koristi istu PCIe vezu
                        link_free = max(link_free, t) + swap_fix + sz / pcie
                if used + need > cap:
                    continue
            if can_offload and a["turns"] > 0 and pcie > 0 and a.get("evicted"):
                link_free = max(link_free, t) + swap_fix + need / pcie
                a["swap_done"] = link_free
            else:
                a["swap_done"] = t
            a["resident"] = True; used += need; peak = max(peak, used)
        # rad uredjaja u ovom koraku
        pf = [a for a in ag if a["phase"] == "need_prefill" and a["resident"] and a.get("swap_done", 0) <= t]
        # granica tokena spojenog prolaza (pcap); ranije se zvala cap i prepisivala memorijsku granicu cap iz zaglavlja
        pcap = OPT.get("pf_batch_tokens") or 0
        if OPT.get("pf_policy") == "adaptive" and pf:      # 0.3.5 (D-012): granica samo za duge ulaze ili spor korak
            longest = NEW if any(a["turns"] > 0 for a in pf) else 0   # novi tokeni kruga; hladan pocetak se ne broji
            pcap = OPT["pf_cap_tokens"] if (longest >= OPT["pf_long_tokens"] or last_gen_dt > OPT["pf_step_target_s"]) else 0
        if OPT["fuse"] and pcap:                            # 0.3.3: granica spojenog prolaza; ostali cekaju sledeci
            pf.sort(key=lambda a: a.get("t_arrive", 0)); keep = []
            for a in pf:
                T_ = a["ctx"] if a["turns"] == 0 else NEW
                if not keep or sum(x["ctx"] if x["turns"] == 0 else NEW for x in keep) + T_ <= pcap:
                    keep.append(a)
            pf = keep
        gens = [a for a in ag if a["phase"] == "gen" and a["resident"]]
        dt = 0.0
        if OPT["fuse"]:
            items = tuple(sorted((int(a["ctx"] if a["turns"] == 0 else NEW),
                                  0 if a["turns"] == 0 else int(a["ctx"] - NEW) // 4096 * 4096) for a in pf))
            avg = (int(sum(a["ctx"] for a in gens) / len(gens)) // 4096 * 4096 + 4096) if gens else 0
            if items or gens:
                dt = iter_s(vname, mem, items, len(gens), avg, okey)
            pf_done = True
        else:
            pf_done = False
        for a in ([] if pf_done else pf):
            T = a["ctx"] if a["turns"] == 0 else NEW
            ctxb = 0 if a["turns"] == 0 else int(a["ctx"] - NEW) // 4096 * 4096
            dt += prefill_s(vname, mem, int(T), ctxb, okey)
        if gens and not pf_done:
            avg = int(sum(a["ctx"] for a in gens) / len(gens)) // 4096 * 4096 + 4096
            dt += step_s(vname, mem, len(gens), avg, okey)
        if gens and dt > 0.0:
            last_gen_dt = dt
        if dt == 0.0:
            # nista za raditi: skok do sledeceg dogadjaja
            nxt = [a["t_ready"] for a in ag if a["phase"] == "tool"] + \
                  [a.get("swap_done", t) for a in ag if a["phase"] == "need_prefill" and a["resident"]] + \
                  [link_free if link_free > t else SIM_LIMIT_S]
            t = max(t + 1e-3, min(nxt))
            continue
        t += dt
        for a in pf:
            a["phase"] = "gen"; a["gen_left"] = GEN; a["last_active"] = t
            if a["turns"] > 0:            # hladan pocetak (prvi krug) se ne racuna u odziv
                ttft.append(t - a["t_arrive"])
        for a in gens:
            em = min(OPT["mtp_accept"], a["gen_left"])
            a["gen_left"] -= em; tokens += em; a["last_active"] = t
            if a["gen_left"] <= 0:
                if a["turns"] > 0:
                    turn_t.append(t - a["t_arrive"])
                a["ctx"] += GEN; a["turns"] += 1
                if a["turns"] >= TURNS:
                    a["phase"] = "done"
                else:
                    a["phase"] = "tool"; a["t_ready"] = t + rnd.uniform(TOOL_MIN, TOOL_MAX)
    ttft.sort(); turn_t.sort()
    p = lambda q, x=ttft: x[min(len(x) - 1, int(q * len(x)))] if x else float("nan")
    return dict(device=dev, agents=n_agents, turns_done=len(ttft), p50_ttft_s=round(p(0.5), 2),
                p95_ttft_s=round(p(0.95), 2),
                p95_turn_s=round(p(0.95, turn_t), 2), tok_s_total=round(tokens / max(t, 1e-9)),
                mem_peak_GB=round(peak + WEIGHTS_GB + shared_gb(), 1), sim_time_s=round(t, 1))


SOFT = dict(kv_bits=8, share=True, mtp_draft=3, mtp_accept=2.5, prefetch=0.5)   # softverske mere, za SVE uredjaje
LEVERS = [  # (grupa, oznaka, izmene OPT)
    ("A", "osnova (stanje FP16, KV BF16)", {}),
    ("A", "KV u FP8", dict(kv_bits=8)),
    ("A", "deljeni prefiks", dict(share=True)),
    ("A", "MTP 3 predloga, 2.5 prihvaceno", dict(mtp_draft=3, mtp_accept=2.5)),
    ("A", "unapred vracanje 0.5 s", dict(prefetch=0.5)),
    ("B", "softver za sve (FP8+prefiks+MTP+vracanje)", SOFT),
    ("B", "  isto, KV NVFP4", dict(SOFT, kv_bits=4.5)),
    ("B", "  isto, MTP slabiji (1.8)", dict(SOFT, mtp_accept=1.8)),
    ("C", "  + K1 atencija 0.5->0.7", dict(SOFT, k1_attn_eff=0.7)),
    ("C", "  + K1 +50% MAC", dict(SOFT, k1_mm_scale=1.5)),
    ("C", "  + K1 oba", dict(SOFT, k1_attn_eff=0.7, k1_mm_scale=1.5)),
    ("C", "  + K1 oba, i GPU/Mac atencija 0.7", dict(SOFT, k1_attn_eff=0.7, k1_mm_scale=1.5, gpu_attn_eff=0.7)),
    ("D", "  + retka atencija top-2048 (svi)", dict(SOFT, topk=2048)),
    ("D", "  + retka atencija + K1 oba", dict(SOFT, topk=2048, k1_attn_eff=0.7, k1_mm_scale=1.5)),
]
TURN_LIMIT_S = 10.0   # kriterijum 2 (pretpostavka): ceo krug (izlaz alata -> 300 tokena gotovo) za p95 < 10 s


def max_ok(dev, ns):
    """Najveci broj agenata za dva kriterijuma: p95 odziva (prvi token) < 1 s, i p95 celog kruga < 10 s."""
    # 0.3.6: the first failure ends each criterion. Past the memory limit few agents finish, so p95 can dip under
    # the limit again (D-64 Quad 64k: 9.3 s at 704 agents after 25 s at 640); that is not a valid operating point.
    b1 = b2 = 0; rows = []; f1 = f2 = False
    for n in ns:
        r = simulate(dev, n); rows.append(r)
        if r["p95_ttft_s"] < 1.0 and not f1:
            b1 = n
        else:
            f1 = True
        if r["p95_turn_s"] < TURN_LIMIT_S and not f2:
            b2 = n
        else:
            f2 = True
        if r["p95_ttft_s"] > 5 and r["p95_turn_s"] > 3 * TURN_LIMIT_S:
            break
    return b1, b2, rows


def suite(ns, tag):
    base = dict(OPT)
    out = []
    short = {"K1-22 Duo 128 GB": "K1-22", "K1-16 Duo 256 GB": "K1-16", "RTX PRO 6000 96 GB": "RTX", "Mac M5 Ultra 256 GB": "Mac"}
    print(f"  {'mera':44} " + "  ".join(f"{v:>11}" for v in short.values()) + "   (odziv<1s / krug<10s)")
    for grp, name, ch in LEVERS:
        OPT.clear(); OPT.update(base); OPT.update(ch)
        cells = []
        for dev in DEVICES:
            b1, b2, rows = max_ok(dev, ns)
            tok = next((r["tok_s_total"] for r in rows if r["agents"] == b2), 0)
            out.append(dict(context_s0=S0, new=NEW, group=grp, lever=name.strip(), device=dev,
                            max_agents_ttft_p95_lt_1s=b1, max_agents_turn_p95_lt_10s=b2, tok_s_total_at_turn_max=tok))
            cells.append(f"{b1:>5}/{b2:<5}")
        print(f"{grp} {name:44} " + "  ".join(cells))
    OPT.clear(); OPT.update(base)
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", f"swarm_levers{tag}.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)


def main():
    import argparse
    global S0, NEW, TURNS
    ap = argparse.ArgumentParser()
    ap.add_argument("--s0", type=int, default=S0); ap.add_argument("--new", type=int, default=NEW)
    ap.add_argument("--turns", type=int, default=TURNS); ap.add_argument("--tag", default="")
    ap.add_argument("--ns", default="8,16,32,48,64,80,96,112,128,160,192,256")
    ap.add_argument("--kv-bits", type=float, default=OPT["kv_bits"]); ap.add_argument("--share", action="store_true")
    ap.add_argument("--mtp-draft", type=int, default=0); ap.add_argument("--mtp-accept", type=float, default=1.0)
    ap.add_argument("--prefetch", type=float, default=0.0)
    ap.add_argument("--suite", action="store_true", help="pusti svaku meru posebno i sve zajedno")
    a = ap.parse_args(); S0, NEW, TURNS = a.s0, a.new, a.turns
    OPT.update(kv_bits=a.kv_bits, share=a.share, mtp_draft=a.mtp_draft, mtp_accept=a.mtp_accept, prefetch=a.prefetch)
    ns = [int(x) for x in a.ns.split(",")]
    print(f"Pocetni kontekst {S0}, novih tokena po krugu {NEW}, krugova {TURNS}, opcije {OPT}")
    if a.suite:
        suite(ns, a.tag); return
    rows = []
    for dev in DEVICES:
        for n in ns:
            r = simulate(dev, n); rows.append(r)
            print(f"{dev:22} {n:4} agenata: odziv p50 {r['p50_ttft_s']:6} s, p95 {r['p95_ttft_s']:6} s, "
                  f"ukupno {r['tok_s_total']:5} tok/s, krugova {r['turns_done']}, memorija najvise {r['mem_peak_GB']} GB")
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", f"swarm_sim{a.tag}.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print("\nNajveci broj agenata sa p95 odziva < 1 s:")
    for dev in DEVICES:
        ok = [r["agents"] for r in rows if r["device"] == dev and r["p95_ttft_s"] < 1.0]
        print(f"  {dev:22} {max(ok) if ok else '< ' + str(ns[0])}")


if __name__ == "__main__":
    main()
