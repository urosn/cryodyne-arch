# Merni test za agente: pamćenje stanja (CRYODYNE Agent Cache Benchmark), v0.1

Cilj: izmeriti koliko brže agent odgovara kada se stanje sesije pamti, pa se u svakom krugu
obrađuju samo novi tokeni, i koliko sesija jedan uređaj može da drži u memoriji. To je mera po
kojoj se K1 poredi sa konkurencijom na terenu agenata, a ne samo u tokenima/s.

## Analitički rezultat (step2/agent_cache_model.py, results/agent_cache.csv)

Agent: početni kontekst 8192 tokena, u svakom krugu 2048 tokena izlaza alata i 300 tokena
odgovora, 20 krugova (konačni kontekst ~55k).

| Kartica | Model | Odziv u 20. krugu bez / sa kešom | Snimak sesije | Snimaka na kartici |
| --- | --- | --- | --- | --- |
| K1-22 | Nemotron-H 56B | 81 s → 3.3 s | 2.7 GB | 9 |
| K1-22 | Qwen3-Next 80B | 9.6 s → 0.5 s | 1.4 GB | 10 |
| K1-22 | Llama 3.1 70B (transformer) | 147 s → 7.7 s | 18 GB | 1 |
| K1-22 Duo | Qwen3-Next 80B | 5.4 s → 0.3 s | 1.4 GB | 52 |
| K1-16 Duo | Qwen3-Next 80B | 2.1 s → 0.12 s | 1.4 GB | 134 |

**Kako ovo čitati.** Ubrzanje od pamćenja (18–25 puta u 20. krugu) dobija se i kod transformera,
i softver na GPU-u ga već koristi (prefix caching). Prednost hibrida nije u samom ubrzanju, nego
u **veličini snimka**: na kontekstu od ~55k snimak hibrida je 1.4–2.7 GB, a transformera 18 GB.
Zato hibrid na istoj memoriji drži **6–13 puta više sesija**. Snimak hibrida čini uglavnom KV keš
retkih slojeva sa atencijom, a ne rekurentno stanje (oko 0.04–0.1 GB); KV u FP8 bi ga prepolovio.

## Šta se meri u stvarnom testu

1. **Odziv po krugu (time to first token)** sa i bez pamćenja, za 20 krugova.
2. **Vreme nastavka sesije (resume latency):** učitavanje snimka iz memorije kartice ili iz RAM-a
   računara i prvi token.
3. **Broj sesija po uređaju** pri zadatom odzivu (npr. ispod 1 s), uz zamenu snimaka između
   kartice i RAM-a.
4. **Vreme grananja (fork latency):** jedna sesija → 8 grana.
5. Ukupno vreme izvršavanja agentskog zadatka i potrošnja energije po zadatku.

## Kako da se izvede pre nego što K1 postoji

- **Faza 1 (odmah, na GPU-u):** isti scenario na RTX 5090 / H100 sa vLLM-om, sa i bez prefix
  caching-a, za Qwen3-Next i Nemotron-H. Treba proveriti u kojoj meri vLLM danas podržava pamćenje
  prefiksa za hibridne modele (Mamba/GDN slojeve) — to je deo testa.
- **Faza 2 (FPGA / simulator):** upravljač stanja K1 u simulaciji po taktu (korak 6).
- **Faza 3 (silicijum):** isti test na kartici, objavljen javno sa skriptama.

Objavljivanje ovog testa (skripte i rezultati) predlaže se kao deo izgradnje zajednice.

## Simulacija sa čekanjem na alate (step2/swarm_sim.py, dodato 30. nov)

Simulacija po događajima: N agenata, Qwen3-Next 80B (MXFP4), svaki krug = izlaz alata (NEW tokena)
→ obrada novih tokena uz pamćenje stanja → 300 generisanih tokena → čekanje na alat 1–10 s.
Kada nema memorije, snimci agenata koji čekaju alat izbacuju se u RAM računara preko PCIe-a
(K1: 25–50 GB/s i 1 ms fiksno, hardverski upravljač stanja; RTX PRO 6000: 50 GB/s i 5 ms,
softversko premeštanje — pretpostavke). Mac nema odvojen RAM. Prvi krug (hladan početak) se ne
računa u odziv. Mera: najveći broj agenata za koji je p95 odziva ispod 1 s.

| Scenario | K1-22 Duo | K1-16 Duo | RTX PRO 6000 | Mac M5 Ultra 256 |
| --- | --- | --- | --- | --- |
| Osnovni: početak 8k, +2048 po krugu, 10 krugova (`results/swarm_sim.csv`) | 32 | **112** | 96 | 8 |
| Dug kontekst: početak 64k (`swarm_sim_ctx64k.csv`) | 8 | **48** | 24 | < 4 |
| Kratki izlazi alata: +512 po krugu (`swarm_sim_new512.csv`) | 128 | **≥ 256** | 160 | 112 |

**Nalazi:**
1. Kod kraćeg konteksta K1-16 Duo i RTX PRO 6000 su skoro izjednačeni (112 prema 96): usko grlo
   je obrada novih tokena (izlaza alata), dakle računanje, a ne memorija.
2. Kod dugog konteksta K1-16 Duo podnosi dvostruko više agenata (48 prema 24), a preko granice
   RTX PRO 6000 naglo gubi odziv (p95 ~17 s na 32 agenta), jer premešta snimke od nekoliko GB
   kroz PCIe.
3. Za agente je obrada ulaza (prefill) važnija nego što je pretpostavljeno: agent čita mnogo
   više tokena (izlazi alata) nego što generiše. To je argument za više računanja u K1-16.
4. Mac je u ovom radu najslabiji, jer ima najmanje računanja za obradu ulaza.

## Dopuna v2 (30. nov): iste softverske mere za sve uređaje

Tabela iznad je dobijena dok je GPU radio sa KV-om u BF16 i bez MTP-a, a korak dekodiranja čitao
stanje u FP32. U v2 je stanje svuda FP16, dodata je druga granica (p95 celog kruga < 10 s) i
mere koje postoje i u softveru za GPU (FP8/NVFP4 KV, deljenje prefiksa, MTP sa odloženim upisom,
unapred vraćanje). Sa istim merama na obe strane, K1-16 Duo prema RTX PRO 6000 na 64k: **40/40
prema 32/32 (~1,25×)** umesto 48 prema 24. Prednost vraćaju samo hardverske poluge u računanju
obrade ulaza. Sve tabele, nalazi i izvori: `step2/SWARM_LEVERS.md`; rezultati:
`results/swarm_levers*.csv`. Pokretanje: `python3 swarm_sim.py --suite [--s0 65536 | --new 512]`.

> **ISPRAVKA (30. nov):** sva poređenja sa RTX PRO 6000 u ovom dokumentu koriste 500 TFLOPS FP8;
> tačno je 1008. Važeći brojevi: `K1_REVC.md`.
