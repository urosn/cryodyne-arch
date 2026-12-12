# K1-link — sloj veze čip–čip i čvor–čvor (Xcry 0.3.9, D-018)

Status: specifikacija 0.1 (12. dec 2026), task 78. Model u xcrysim (`DMA.NET`, `card_chips`, `net_*` u `xcry.yaml`),
RTL prototip u `rtl/xcry_k1link.v` (task 80). Brojevi propusnosti i kašnjenja su PROCENE dok ne stigne ponuda za
SerDes i Ethernet IP (task 79).

## 1. Slojevi

| Sloj | Sirov način (unutar kartice) | Ethernet način (kablovi, svič) |
| --- | --- | --- |
| PHY | 8 linija × 32 Gb/s NRZ po portu, 128b/130b | 2 × 100GBASE-R po portu (4 × 25,78 Gb/s, 64b/66b, RS-FEC 528/514) |
| Okvir | SOF, zaglavlje, podaci, LCRC-32, EOF | Ethernet II: MAC odredišta / izvora, EtherType **0x88B5**, zaglavlje, podaci, FCS |
| Pouzdanost | Go-Back-N po linku | Go-Back-N po linku (direktan kabl) ili po paru čvorova (kroz svič, bit E2E) |
| Tok | krediti po virtuelnom kanalu | krediti po VC; kroz svič još i prozor po odredištu |
| ISA | NOC.*, DMA.* sa brojem čipa u adresi (do 8 čipova kartice) | samo `DMA.NET` (16-bitni broj čvora) |

Isti kontroler služi oba načina; bira se po portu (registar `mode` kontrolera, piše ga drajver pri obuci linka).
Ethernet MAC adresa čvora je lokalno administrirana: `02:4B:31:00:nn:nn` (nn = broj čvora). Podrazumevani teret je
1.024 B (staje u MTU 1.500); sa jumbo okvirima do 4.096 B.

## 2. Zaglavlje (16 B, little-endian)

| Bitovi | Polje | Značenje |
| --- | --- | --- |
| [3:0] | type | 0 DATA, 1 ACK, 2 NAK, 3 CREDIT, 4 SIGNAL (samo semafor), 5 READ_REQ (rezervisano) |
| [4] | vc | 0 = zahtevi i podaci, 1 = odgovori, potvrde i signali (ne blokira VC 0, nema zastoja u krug) |
| [5] | last | poslednji okvir jednog `DMA.NET`: posle upisa podataka odredište radi `sem s += 1` |
| [6] | e2e | redni brojevi važe po paru čvorova (kroz svič), ne po linku |
| [7] | — | rezervisano, 0 |
| [19:8] | seq | redni broj okvira (12 bita, po modulu 4.096); prozor ≤ 2.047 |
| [31:20] | ack | kumulativna potvrda suprotnog smera (poslednji primljen u redu), nosi se u svakom okviru |
| [47:32] | dst_node | odredišni čvor (16 bita; unutar kartice = broj čipa) |
| [63:48] | src_node | izvorni čvor |
| [68:64] | dst_tile | polje na odredištu (0..31) |
| [73:69] | sem | semafor na odredišnom polju (0 = bez signala) |
| [85:74] | len | dužina tereta u bajtovima (0..4.095; 0 = kontrolni okvir) |
| [125:86] | addr | 40-bitna adresa na odredištu: SRAM polja (< 4 MB) ili LPDDR5X (DRAM_BASE + pomeraj) |
| [127:126] | — | rezervisano, 0 |

CREDIT okvir nosi u `addr[15:0]` broj vraćenih kredita (jedinica 256 B) i u `vc` kanal na koji se odnosi.

## 3. Pouzdanost (Go-Back-N)

- Pošiljalac čuva poslate okvire u baferu za ponavljanje dok ih ne potvrdi `ack`. Veličina po portu ≥ propusnost × RTT:
  sirov port 28 GB/s × ~1 µs ≈ 28 KB, Ethernet 24 GB/s × ~2 µs (sa svičem) ≈ 48 KB; predlog **64 KB po portu**.
- Prijemnik prima samo `seq == očekivani`; okvir sa greškom (LCRC / FCS) ili van reda odbacuje i šalje NAK sa
  poslednjim dobrim brojem (najviše jedan NAK dok ne stigne očekivani). Na NAK pošiljalac ponavlja od `ack + 1`.
- Tajmer: ako potvrda ne stigne za `t_replay` (sirov 2 µs, Ethernet 10 µs, kroz svič 50 µs), pošiljalac ponavlja ceo
  prozor. Posle 8 uzastopnih ponavljanja link je pao: `LINK_ERR` svim nalozima tog linka, drajver radi ponovnu obuku.
- Potvrde idu u svakom okviru suprotnog smera; kad nema saobraćaja, ACK okvir najkasnije posle 32 primljena okvira
  ili 1 µs.
- Kroz svič (e2e = 1) isti mehanizam radi po paru (src_node, dst_node); svič sme da odbaci okvir, tajmer ga ponavlja.
  Kontroler drži stanje za ≤ 64 aktivna para (tabela u kontroleru, CAM po dst_node).

## 4. Tok (krediti)

Prijemnik oglasi bafer svakog VC-a u kreditima od 256 B (predlog: VC0 32 KB = 128 kredita, VC1 4 KB = 16). Pošiljalac
šalje okvir VC-a samo dok ima kredita za njegovu dužinu; prijemnik vraća kredite kad okvir upiše u SRAM / LPDDR5X
(CREDIT okvir ili zajedno sa ACK). Kroz svič krediti važe po paru čvorova (kao prozor), a svič sme da odbaci okvir.

## 5. Redosled i vidljivost

- Okviri jednog `DMA.NET` stižu i upisuju se redom; semafor (`last`) se podiže tek kad su svi bajtovi upisani, isto kao
  `DMA.2D` / `NOC.SEND` (task 62: V(s) posle potvrde odredišta).
- Nalog `DMA.NET` je na izvoru završen (red DMA ga oslobađa, `FENCE.ACC` čeka na njega) kad je poslednji okvir potvrđen:
  po linku (direktno) ili od odredišnog čvora (e2e). Tek tada se izvorni bafer sme menjati.
- Dva `DMA.NET` istog polja ka istom čvoru stižu redom; ka različitim čvorovima nema garancije.

## 6. ISA (Xcry 0.3.9)

- `DMA.NET td_dst, td_src, w, s` (custom-0, funct3 1, op 3): `P(w)`; kopija `src` (lokalno) → `td_dst.base` u polju
  `xcry_netdst[20:16]` čvora `xcry_netdst[15:0]`; `sem s += 1` na odredišnom polju posle upisa. Isti tip i raspored na obe
  strane (bez konverzije). Adresa odredišta je lokalna za to polje (SRAM) ili `DRAM_BASE + pomeraj` (LPDDR5X čvora).
- CSR `xcry_netdst` (0x7CA, čita / piše): `[15:0]` čvor, `[20:16]` polje. Vrednost se uzima pri izdavanju naloga.
- CSR `xcry_node` (0x7CB, samo čitanje): broj ovog čvora (čipa) u mreži; postavlja ga drajver preko kontrolera čipa.
- Adrese NOC.* / DMA.* / SEM.SIGNAL.R ka čipu van kartice daju `RANGE` (takvi prenosi idu samo preko `DMA.NET`).
- Nema deljene memorije između kartica i nema čitanja sa udaljenog čvora (READ_REQ je rezervisan za kasnije).

## 7. Vremenski model u xcrysim (procena)

`card_chips` (čipova po kartici, 0 = svi čipovi simulacije na jednoj kartici), `net_bytes_per_cycle` 27 (24,4 GB/s po portu
na 0,9 GHz), `net_ports` 1 (portova na konektoru), `net_latency` 300 ciklusa (~330 ns: PHY, RS-FEC, MAC, kontroler, kabl),
`net_switch_latency` 0 (225 ≈ 250 ns za svič). `DMA.NET` unutar kartice ide preko sirovog linka (`c2c_*`).
