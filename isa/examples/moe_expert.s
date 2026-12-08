# 9.4 MoE, polja 1 i 2: ekspert. Tezine eksperta (64 x 64, FP8) stalno stoje u SRAM-u polja.
# Domacin postavlja: a7 = broj eksperta e; konstante WE, INBOX, OUTB, REPLY (adresa
# prijemnog bafera za eksperta 0 na polju 0; ekspert e pise na REPLY + e*0x1000).
.equ BF16, 1
.equ FP8, 3
.equ RB, 0x01

    li t0, WE                    # tezine eksperta odmah u niz, pre nego sto stignu tokeni
    TD.SET td0, t0, base
    li t0, 64
    TD.SET td0, t0, rows
    TD.SET td0, t0, cols
    TD.SET td0, t0, stride
    li t0, FP8
    TD.SET td0, t0, dt
    MX0.LDW td0
    MX0.SWAP
    li t0, 1                     # epilog: SiLU
    MX0.CFG t0, f0

    SEM.WAIT sem1                # stigli su tokeni (zaglavlje + redovi)
    li t0, INBOX
    lw s7, 0(t0)                 # broj tokena
    beqz s7, empty

    addi t0, t0, 64              # td1: tokeni, n x 64 FP8
    TD.SET td1, t0, base
    TD.SET td1, s7, rows
    li t0, 64
    TD.SET td1, t0, cols
    TD.SET td1, t0, stride
    li t0, FP8
    TD.SET td1, t0, dt
    li t0, OUTB                  # td2: rezultat, n x 64 BF16
    TD.SET td2, t0, base
    TD.SET td2, s7, rows
    li t0, 64
    TD.SET td2, t0, cols
    li t0, 128
    TD.SET td2, t0, stride
    li t0, BF16
    TD.SET td2, t0, dt
    MX0.ZERO acc0
    MX0.MM acc0, td1
    MX0.ST td2, acc0, s=2

    slli t1, a7, 12              # td3: prijemni bafer na polju 0
    li t0, REPLY
    add t0, t0, t1
    TD.SET td3, t0, base         # polje 0: pomeraj prozora je 0
    li t0, RB
    TD.SET td3, t0, basehi
    TD.SET td3, s7, rows
    li t0, 64
    TD.SET td3, t0, cols
    li t0, 128
    TD.SET td3, t0, stride
    li t0, BF16
    TD.SET td3, t0, dt
    NOC.SEND td3, td2, s=3, w=2  # ceka rezultat niza, na kraju sem3 += 1 na polju 0
    FENCE.ACC
    wfi
empty:
    li t0, 0
    SEM.SIGNAL.R sem3, t0        # nema tokena: samo javi polju 0
    wfi
