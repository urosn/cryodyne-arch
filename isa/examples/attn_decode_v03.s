# 9.2 (v0.3) Korak dekodiranja atencije sa spojenim softmax-om u epilogu niza.
# MX0.ST sa rowop=OSM racuna max po redu, exp, sumu i alfa (online softmax) dok prazni akumulator;
# MX0.RSCALE skalira izlazni akumulator acc1 sa alfa; MX0.ST sa rowop=NORM deli sa l na kraju.
# VPU se ne koristi. Isti racun kao attn_decode.s; G upitnih glava deli jednu KV glavu.
# KV kes je u LPDDR5X u stranicama od 16 tokena; tabele stranica su u lokalnom SRAM-u.
# Obrada ide po komadima od 64 tokena (4 stranice), sa "online" softmax-om (kao FlashAttention).
# Domacin postavlja konstante adresa (Q, KTAB, VTAB, ..., OUT), KPOOL, VPOOL i G, D, NCH.
# Pocetno stanje: MROW = -inf, LROW = 0, OACC = 0.
.equ FP32, 0
.equ BF16, 1
.equ FP8, 3
.equ U32, 8


    li t0, Q                      # td0: upiti Q, G x 64, FP8
    TD.SET td0, t0, base
    li t0, G
    TD.SET td0, t0, rows
    li t0, 64
    TD.SET td0, t0, cols
    TD.SET td0, t0, stride
    li t0, FP8
    TD.SET td0, t0, dt

    li t0, KPOOL                  # td1: jedna stranica K u LPDDR5X (16 x 64)
    TD.SET td1, t0, base
    li t0, VPOOL                  # td3: jedna stranica V
    TD.SET td3, t0, base
    li t0, 0x80
    TD.SET td1, t0, basehi
    TD.SET td3, t0, basehi
    li t0, 16
    TD.SET td1, t0, rows
    TD.SET td3, t0, rows
    li t0, 64
    TD.SET td1, t0, cols
    TD.SET td1, t0, stride
    TD.SET td3, t0, cols
    TD.SET td3, t0, stride
    li t0, FP8
    TD.SET td1, t0, dt
    TD.SET td3, t0, dt

    li t0, BUFK                   # td5, td6: komad K i V u SRAM-u, 64 x 64
    TD.SET td5, t0, base
    li t0, BUFV
    TD.SET td6, t0, base
    li t0, 64
    TD.SET td5, t0, rows
    TD.SET td5, t0, cols
    TD.SET td5, t0, stride
    TD.SET td6, t0, rows
    TD.SET td6, t0, cols
    TD.SET td6, t0, stride
    li t0, FP8
    TD.SET td5, t0, dt
    TD.SET td6, t0, dt


    li t0, PBUF                   # td7: P (G x 64, FP8)
    TD.SET td7, t0, base
    li t0, G
    TD.SET td7, t0, rows
    li t0, 64
    TD.SET td7, t0, cols
    TD.SET td7, t0, stride
    li t0, FP8
    TD.SET td7, t0, dt

    fli f1, 1/sqrt(D)             # skala ocena
    MX0.ZERO acc1                 # izlazni akumulator
    SEM.SIGNAL sem6               # BUFK, BUFV i PBUF su na pocetku slobodni
    SEM.SIGNAL sem7
    SEM.SIGNAL sem8
    li s2, 0
chunk:
    slli t1, s2, 4
    li t0, KTAB                   # td2: tabela stranica K (par td1/td2)
    add t0, t0, t1
    TD.SET td2, t0, base
    li t0, VTAB                   # td4: tabela stranica V (par td3/td4)
    add t0, t0, t1
    TD.SET td4, t0, base
    li t0, 1
    TD.SET td2, t0, rows
    TD.SET td4, t0, rows
    li t0, 4
    TD.SET td2, t0, cols
    TD.SET td4, t0, cols
    li t0, 16
    TD.SET td2, t0, stride
    TD.SET td4, t0, stride
    li t0, U32
    TD.SET td2, t0, dt
    TD.SET td4, t0, dt
    li t0, 0
    TD.SET td5, t0, layout
    DMA.GATHER td5, td1, s=1, w=6 # K -> BUFK, kad ga prethodni MX0.LDW pusti
    DMA.GATHER td6, td3, s=2, w=7 # V -> BUFV
    li t0, 1
    TD.SET td5, t0, layout        # BUFK citan kao K^T

    li t0, STAT                   # td2 (deskriptor je vec uhvacen): statistika redova, G x 4 FP32 (m, l, alfa, -)
    TD.SET td2, t0, base
    li t0, G
    TD.SET td2, t0, rows
    li t0, 4
    TD.SET td2, t0, cols
    li t0, 16
    TD.SET td2, t0, stride
    li t0, FP32
    TD.SET td2, t0, dt

    MX0.LDW td5, s=6, w=1         # tezine = K^T; BUFK slobodan kad se ucita
    MX0.SWAP
    MX0.ZERO acc0
    MX0.MM acc0, td0              # ocene = Q K^T
    li t0, 64 + 128 + 1024        # epilog: skala f1, rowop = OSM, statistika u td2
    MX0.CFG t0, f1
    MX0.ST td7, acc0, s=3, w=8    # P = exp(S - m') u FP8; m, l, alfa u STAT (ceka da PV pusti PBUF)
    MX0.RSCALE td2, acc1, s=5, w=3   # acc1 *= alfa
    MX0.LDW td6, s=7, w=2         # tezine = V
    MX0.SWAP
    MX0.MM acc1, td7, s=8, w=5    # acc1 += P V
    addi s2, s2, 1
    li t2, NCH
    blt s2, t2, chunk

    li t0, OUT                    # izlaz O / l u BF16
    TD.SET td7, t0, base
    li t0, 128
    TD.SET td7, t0, stride
    li t0, BF16
    TD.SET td7, t0, dt
    li t0, 256 + 1024             # rowop = NORM, statistika u td2, bez skale
    MX0.CFG t0, f0
    MX0.ST td7, acc1, s=4
    SEM.WAIT sem4
    wfi
