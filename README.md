<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo/k1-logo-dark.svg">
    <img alt="CRYODYNE™ K1 — AI accelerator, hybrid SSM + attention" src="assets/logo/k1-logo-light.svg" width="560">
  </picture>
</p>

# CRYODYNE™ — arhitektura čipa pre RTL-a

Radni repozitorijum za korake 0–9 projektovanja arhitekture CRYODYNE AI čipa
(hibridni SSM/linearna rekurencija + atencija; formati FP8 i MXFP4/NVFP4 — vidi `DECISIONS.md`).

## Struktura

| Direktorijum | Korak | Sadržaj | Status |
| --- | --- | --- | --- |
| `step0/` | 0 — skup opterećenja | `workloads.yaml` (modeli, formati, scenariji), `footprint.py` (memorijski otisak) | gotovo, v0.2 (bez ternarnih formata) |
| `step1/` | 1 — karakterizacija na GPU-u | merenje slojeva na stvarnim dimenzijama, ceo Nemotron-H 8B, tragovi za Chakra; 1c: roj agenata u vLLM-u (`run_agent_swarm.sh`); 1d: kodiranje eksponenata (`exponent_entropy.py`) | čeka pokretanje na GPU-u |
| `step2/` | 2a — analitička procena | `P012_KV_SAZIMANJE.md`, `Q027_POLJE_DEKODIRANJE.md`, `q027_token.py`, `arch_model.py`, `noc_model.py`, `agent_cache_model.py`, `swarm_sim.py`, `llmcompass_check.py` (2b), `lexi_check.py`, `variants.yaml`, `K1_REVB.md`, `BENCHMARK_AGENT.md`, `SWARM_LEVERS.md`, `K1_REVC.md`, `revc_sensitivity.py`, `Q030_JEPA_WM.md` i `jepa_wm.py` (modeli sveta), `results/` | gotovo, v0.1; čeka kalibraciju iz koraka 1 |
| `step4/` | 4 — sopstveni modeli jedinica | `attn_tile_model.py` (atencija na sistoličkom nizu, provera po taktu), `README.md` | 4a gotovo |
| `step5b/` | 5b — TCO model kartice i servera | `tco_model.py`, `tco_assumptions.yaml`, rezultati i `README.md` | v0.1 |
| `step3/` | 3 — površina, takt, snaga | `rtl/pe_fp8.v` (sinteza na ASAP7), `power_area_estimate.py`, `README.md` (i šta treba od PDK-a) | gruba procena, čeka PDK |
| `step6/` | 6 (i 8a) — polje po događajima, raspored | `tile_sim.py`, `README.md` | 6a/8a gotovo |
| `step7/` | 7 — više čipova, kartica Duo | `disagg_sim.py` (podeljene uloge), `c2c_model.py` (saobraćaj C2C), `README.md` | 7a/7b prvi model |
| `isa/` | skup instrukcija Xcry 0.2 | `xcry.yaml` (izvor istine), `XCRY_REFERENCA.md`, simulator `xcrysim/`, primeri i testovi | nacrt 0.2, svi primeri prolaze |
| `step8/`, `step9/` | 8–9 | dodaju se redom | — |

Prva kartica je za radne stanice (scenariji P1–P7 imaju prednost); serverska kartica dolazi druga.
Sve odluke i otvorena pitanja: [`DECISIONS.md`](DECISIONS.md). Rečnik imena: [`IMENA.md`](IMENA.md).
Izveštaj o arhitekturi (PDF, srpski i engleski): [`docs/izvestaj/`](docs/izvestaj/).
Ukupni trošak po agentu (TCO) prema GPU-u iz 2029: [`docs/tco/CRYODYNE_K1_TCO.pdf`](docs/tco/CRYODYNE_K1_TCO.pdf).
Ciljna arhitektura na 22 nm (rev D) i BOM: [`step2/K1_REVD_22.md`](step2/K1_REVD_22.md).
Strategija izlaska na tržište 2029 (Tenstorrent model, YADRO, softver uporedo sa čipom): [`docs/strategija/`](docs/strategija/).
Usklađenost Xcry ISA sa trendovima 2029 i proširenja `Xcry_Z…`: [`isa/Q028_XCRY_2029.md`](isa/Q028_XCRY_2029.md).

## Pravila

- Svaki korak ima svoj direktorijum sa kodom, ulazima, rezultatima i `README.md` izveštajem.
- Promene pretpostavki idu u `step0/workloads.yaml`, nikad direktno u skripte kasnijih koraka.
- Svaki izveštaj razdvaja: **provereno** (izvor), **izračunato** (skripta), **procena**.
- Rezultati merenja sa iznajmljenih mašina čuvaju se u `stepN/results/<datum>_<mašina>/`.

Prateći dokument koraka 0: https://claude.ai/artifact/GwAijmibn4i3gXSZUeqNpf
