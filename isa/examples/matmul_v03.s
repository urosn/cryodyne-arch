# 9.1 (v0.3) Mnozenje matrica: dvostruki bafer tezina + dva akumulatora naizmenicno.
# Upis bloka n (MX0.ST iz acc0) ide kroz port akumulatora dok niz vec racuna blok n+1 u acc1.
# Isti racun kao matmul.s: C = SiLU(A x W), izlaz BF16
# A (M x K, FP8) je u lokalnom SRAM-u, W (K x N, FP8) u LPDDR5X, C (M x N, BF16) u SRAM-u.
# Domacin postavlja: a0 = adresa A, a1 = pomeraj W u LPDDR5X, a2 = adresa C,
#                    a3 = bafer A (4 KB), a4 = bafer B (4 KB); konstante M, K, N.
# Semafori: sem1/sem2 = bafer A/B napunjen, sem3/sem4 = bafer A/B slobodan.
.equ FP8, 3
.equ BF16, 1

    li t0, M
    TD.SET td0, t0, rows        # td0: blok A, M x 64, korak K
    li t0, 64
    TD.SET td0, t0, cols
    li t0, K
    TD.SET td0, t0, stride
    li t0, FP8
    TD.SET td0, t0, dt

    li t0, 64                    # td1: blok W u LPDDR5X, 64 x 64, korak N
    TD.SET td1, t0, rows
    TD.SET td1, t0, cols
    li t0, N
    TD.SET td1, t0, stride
    li t0, FP8
    TD.SET td1, t0, dt
    li t0, 0x80
    TD.SET td1, t0, basehi

    li t0, 64                    # td2, td3: baferi tezina u SRAM-u
    TD.SET td2, t0, rows
    TD.SET td2, t0, cols
    TD.SET td2, t0, stride
    TD.SET td3, t0, rows
    TD.SET td3, t0, cols
    TD.SET td3, t0, stride
    li t0, FP8
    TD.SET td2, t0, dt
    TD.SET td3, t0, dt
    TD.SET td2, a3, base
    TD.SET td3, a4, base

    li t0, M                     # td4: blok C, M x 64, BF16
    TD.SET td4, t0, rows
    li t0, 64
    TD.SET td4, t0, cols
    li t0, N*2
    TD.SET td4, t0, stride
    li t0, BF16
    TD.SET td4, t0, dt
    TD.SET td7, t0, dt         # 0.3: td7 = drugi izlazni blok (za acc1)
    li t0, M
    TD.SET td7, t0, rows
    li t0, 64
    TD.SET td7, t0, cols
    li t0, N*2
    TD.SET td7, t0, stride

    li t0, 1                     # epilog: SiLU, bez skale i biasa
    MX0.CFG t0, f0
    SEM.SIGNAL sem3              # oba bafera su na pocetku slobodna
    SEM.SIGNAL sem4

    li s2, 0                     # s2 = redni broj bloka po N (dva bloka po prolazu)
nloop:
    TD.SET td0, a0, base
    slli t1, s2, 6               # W + nb*64
    add t2, a1, t1
    TD.SET td1, t2, base
    slli t1, s2, 7               # C + nb*64*2
    add t2, a2, t1
    TD.SET td4, t2, base
    MX0.ZERO acc0                 # ceka samo da prethodni upis iz acc0 zavrsi (blokada po akumulatoru)
    li t4, 64*N
    li t5, 64
    li s3, K/128
kloop0:
    DMA.2D td2, td1, s=1, w=3
    TD.ADV td1, t4
    DMA.2D td3, td1, s=2, w=4
    TD.ADV td1, t4
    MX0.LDW td2, s=3, w=1
    MX0.SWAP                     # 0.3: zamena putuje sa talasom aktivacija; ne ceka kraj MX0.MM
    MX0.MM acc0, td0
    TD.ADV td0, t5
    MX0.LDW td3, s=4, w=2
    MX0.SWAP
    MX0.MM acc0, td0              # 0.3: ulazi M taktova posle prethodnog
    TD.ADV td0, t5
    addi s3, s3, -1
    bnez s3, kloop0
    MX0.ST td4, acc0             # ne blokira niz: sledeci blok vec racuna u drugom akumulatoru
    addi s2, s2, 1
    TD.SET td0, a0, base
    slli t1, s2, 6               # W + nb*64
    add t2, a1, t1
    TD.SET td1, t2, base
    slli t1, s2, 7               # C + nb*64*2
    add t2, a2, t1
    TD.SET td7, t2, base
    MX0.ZERO acc1                 # ceka samo da prethodni upis iz acc1 zavrsi (blokada po akumulatoru)
    li t4, 64*N
    li t5, 64
    li s3, K/128
kloop1:
    DMA.2D td2, td1, s=1, w=3
    TD.ADV td1, t4
    DMA.2D td3, td1, s=2, w=4
    TD.ADV td1, t4
    MX0.LDW td2, s=3, w=1
    MX0.SWAP                     # 0.3: zamena putuje sa talasom aktivacija; ne ceka kraj MX0.MM
    MX0.MM acc1, td0
    TD.ADV td0, t5
    MX0.LDW td3, s=4, w=2
    MX0.SWAP
    MX0.MM acc1, td0              # 0.3: ulazi M taktova posle prethodnog
    TD.ADV td0, t5
    addi s3, s3, -1
    bnez s3, kloop1
    MX0.ST td7, acc1             # ne blokira niz: sledeci blok vec racuna u drugom akumulatoru
    addi s2, s2, 1
    li t6, N/64
    blt s2, t6, nloop
    FENCE.ACC
    wfi
