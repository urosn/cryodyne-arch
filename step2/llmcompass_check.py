#!/usr/bin/env python3
"""CRYODYNE korak 2b: unakrsna provera efikasnosti GEMM-a na K1-16 rev C u LLMCompass-u (Princeton, otvoren kod).

LLMCompass simulira mapiranje matrica na sistolicke nizove (preko SCALE-Sim) i memorijsku hijerarhiju.
Ovde se K1-16 rev C opisuje njegovim objektima (32 jezgra/polja, 2 niza 64x64 po polju, 1.22 GHz, 2.5 MB
SRAM po polju, 80 MB globalno, ~1.1 TB/s DRAM) i porede se tri oblika matrica iz nasih scenarija sa
nasom formulom (step4/attn_tile_model.ws_gemm_cycles, potvrdjenom simulacijom po taktu).
FP8 se predstavlja kao int8 (1 bajt) - LLMCompass nema FP8; za taktove i bajtove to je isto.

Pokretanje: python3 llmcompass_check.py --llmcompass /putanja/do/LLMCompass
Rezultat: results/llmcompass_check.csv
"""
import argparse, csv, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--llmcompass", required=True)
    a = ap.parse_args()
    a.llmcompass = os.path.abspath(a.llmcompass); sys.path.insert(0, a.llmcompass)
    os.chdir(a.llmcompass)          # LLMCompass cita tabele SCALE-Sim rezultata relativnom putanjom
    from hardware_model.compute_module import VectorUnit, SystolicArray, Core, ComputeModule, overhead_dict
    from hardware_model.io_module import IOModule
    from hardware_model.memory_module import MemoryModule
    from hardware_model.device import Device
    from software_model.matmul import Matmul
    from software_model.utils import data_type_dict, Tensor

    f = 1.22e9
    vu = VectorUnit(256 * 2, 4, 15, 128, 2, data_type_dict["fp32"])     # >=128 op/takt po nizu
    sa = SystolicArray(64, 64, 1, 1, 4)                                 # FP8 ulaz (1 B), FP32 izlaz
    core = Core(vu, sa, 2, int(2.5 * 1024 ** 2))
    cm = ComputeModule(core, 32, f, 80 * 1024 ** 2, 2048, overhead_dict["TPUv3"])
    dev = Device(cm, IOModule(1092e9 * 0.8, 1e-6), MemoryModule(128e9))
    peak = 32 * 2 * 64 * 64 * 2 * f

    sys.path.insert(0, os.path.join(HERE, "..", "step4"))
    from attn_tile_model import ws_gemm_cycles
    shapes = [
        ("MoE ekspert, 1 agent u prolazu (40 tokena)", 40, 2048, 1024),
        ("MoE ekspert, 4 agenta u prolazu (160 tokena)", 160, 2048, 1024),
        ("projekcija atencije, 2048 tokena", 2048, 2048, 4096),
        ("QK^T blok: 8 glava x 64 tokena x glava 256 x 2048 kljuceva", 512, 256, 2048),
    ]
    rows = []
    for name, M, K, N in shapes:
        mm = Matmul(data_type=data_type_dict["int8"]); _ = mm(Tensor([M, K], data_type_dict["int8"]), Tensor([K, N], data_type_dict["int8"]))
        lat = mm.compile_and_simulate(dev, compile_mode="heuristic-TPU")
        eff_lc = 2 * M * K * N / (lat * peak)
        roof = mm.roofline_model(dev); eff_roof = 2 * M * K * N / (roof * peak)
        # nasa formula: posao podeljen na 64 niza (po kolonama N), jedan niz radi M x K x (N/64)
        n_per = max(64, N // 64)
        cyc, _ = ws_gemm_cycles(M, K, n_per)
        eff_ours = 2 * M * K * N / (cyc / f * peak)
        rows.append(dict(shape=name, M=M, K=K, N=N, eff_llmcompass=round(eff_lc, 3), eff_roofline=round(eff_roof, 3),
                         eff_nasa_formula=round(eff_ours, 3)))
        print(f"  {name:62} LLMCompass {eff_lc:.3f} | roofline {eff_roof:.3f} | nasa formula {eff_ours:.3f}", flush=True)
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "llmcompass_check.csv"), "w", newline="") as fo:
        w = csv.DictWriter(fo, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)


if __name__ == "__main__":
    main()
