# Korak 1c — preciznost rekurentnog stanja (Q-002)

Verzija 0.1, 29. nov 2026. Skripta: `state_precision.py`.

## Pitanje

Korak 2a je pokazao da je preciznost u kojoj se čuva rekurentno stanje jedna od najjačih
poluga arhitekture: stanje u 2 bajta umesto 4 diže scenario D3 sa ~179 na ~288 tokena/s, više
od bilo kog povećanja SRAM-a. Pitanje je da li model to podnosi.

## Kako se meri

Računanje uvek ide u FP32. Posle svakog koraka stanje se zaokruži na ciljni format (BF16, FP16
ili FP8 E4M3 sa faktorom po redu) i takvo ulazi u sledeći korak, kao da je bilo upisano u
memoriju u tom formatu i ponovo pročitano. Tako se meri samo efekat čuvanja.

- **Deo A, sintetički:** rekurencije Mamba-2, Gated DeltaNet i KDA na stvarnim dimenzijama iz
  `workloads.yaml`, sa namerno sporim zaboravljanjem (1−a između 10⁻⁴ i 10⁻¹), što je najteži
  slučaj jer se greška nagomilava. Meri se relativna greška izlaza sloja.
- **Deo B, pravi model:** Nemotron-H 8B u FP32, dekodiranje token po token nad tekstom, sa
  zaokruživanjem stanja u kešu posle svakog koraka. Meri se perpleksija (PPL). Mehanizam je
  proveren na malom nasumičnom Nemotron-H modelu: stanja se pronalaze u kešu, izmena stanja
  menja izlaz modela, a PPL dekodiranja se slaže sa PPL jednog prolaza (razlika ~0.5%).
  Pravi model se meri tek na iznajmljenom GPU-u (`run_step1.sh`).

## Preliminarni rezultati (deo A, procesor, 2048 tokena)

Relativna greška izlaza sloja na kraju sekvence (2048 tokena):

| Sloj (model) | BF16 | FP16 | FP8 E4M3 |
| --- | --- | --- | --- |
| Mamba-2 (Nemotron-H 8B) | 5.1% | 0.62% | 80% |
| Mamba-2 (Nemotron-H 56B) | 4.8% | 0.61% | 84% |
| Gated DeltaNet (Qwen3-Next) | 1.8% | 0.23% | 26% |
| KDA (Kimi Linear) | 1.8% | 0.22% | 25% |

Sirovi podaci: `results/2026-11-29_cpu_preliminary/state_precision_synthetic.json`.

### Kako ovo čitati

1. **FP8 stanje, ovako jednostavno, ne dolazi u obzir.** Greška od 25–84% znači da je izlaz
   sloja suštinski pokvaren.
2. **FP16 je oko 8 puta tačniji od BF16, a zauzima iste 2 bajta.** BF16 ima samo 8 bita mantise,
   FP16 ima 11; za stanje, čije su vrednosti ograničene zaboravljanjem, opseg FP16 je verovatno
   dovoljan. Ako se ovo potvrdi na pravom modelu, **stanje u FP16** daje isti dobitak u
   propusnosti kao BF16, uz mnogo manju grešku.
3. **Mamba-2 nagomilava grešku, delta-pravilo je ispravlja.** Kod Mamba-2 greška raste sa
   dužinom (BF16: 2.5% posle 512 tokena, 5.1% posle 2048, približno kao slučajni hod). Kod
   Gated DeltaNet i KDA greška se ustali (1.7–1.8%), jer pravilo delta pri svakom upisu
   ispravlja ono što je u stanju već zapisano. Za dug kontekst to je argument u korist
   delta-modela, a za Mamba-2 argument da stanje ostane u višoj preciznosti ili da se
   periodično „osvežava".

### Ograničenja

- Ulazi su sintetički, a zaboravljanje namerno sporo; pravi modeli imaju drugačiju raspodelu.
- Greška izlaza jednog sloja nije isto što i gubitak kvaliteta modela: deo greške se kroz
  mrežu poništava, a deo pojačava. Konačan odgovor daje deo B (PPL na pravom modelu).
- Na GPU-u se sintetički deo pušta na 16384 tokena, pa će se videti i da li Mamba-2 greška
  nastavlja da raste.

## Šta ovo menja u arhitekturi (procena, do merenja na modelu)

- Format stanja u čipu treba da bude **konfigurabilan po vrsti sloja** (FP32/FP16/BF16), a ne
  jedan za ceo model.
- Vredi ispitati i **FP8 sa boljim skaliranjem** (po bloku od 32 vrednosti, kao MX formati) ili
  sa stohastičkim zaokruživanjem; jednostavno FP8 skaliranje po redu nije dovoljno.
