# 9.4 MoE, polje 0: usmerivac i razvrstavanje tokena po ekspertima (top-1, dva eksperta).
# Ekspert e radi na polju e+1. Tokeni putuju preko NoC-a, tezine eksperata ostaju na mestu.
# Domacin postavlja konstante: T (broj tokena), X, WR, SC, TABX, TABY, SEND, INBOX, Y.
.equ FP32, 0
.equ BF16, 1
.equ FP8, 3
.equ U32, 8
.equ RB, 0x01                  # visi bajt adrese prozora drugih polja
.equ TSTRIDE, 0x01000000

    # --- ocene usmerivaca: SC = X x WR (T x 2)
    li t0, WR                    # td1: tezine usmerivaca, 64 x 2
    TD.SET td1, t0, base
    li t0, 64
    TD.SET td1, t0, rows
    li t0, 2
    TD.SET td1, t0, cols
    TD.SET td1, t0, stride
    li t0, FP8
    TD.SET td1, t0, dt
    li t0, X                     # td0: tokeni X, T x 64
    TD.SET td0, t0, base
    li t0, T
    TD.SET td0, t0, rows
    li t0, 64
    TD.SET td0, t0, cols
    TD.SET td0, t0, stride
    li t0, FP8
    TD.SET td0, t0, dt
    li t0, SC                    # td2: ocene, T x 2, FP32
    TD.SET td2, t0, base
    li t0, T
    TD.SET td2, t0, rows
    li t0, 2
    TD.SET td2, t0, cols
    li t0, 8
    TD.SET td2, t0, stride
    li t0, FP32
    TD.SET td2, t0, dt
    MX0.LDW td1
    MX0.SWAP
    MX0.ZERO acc0
    MX0.MM acc0, td0
    li t0, 0
    MX0.CFG t0, f0
    MX0.ST td2, acc0, s=1
    SEM.WAIT sem1

    # --- top-1: za svaki token biramo eksperta i punimo tabele pomeraja
    li s4, 0                     # broj tokena za eksperta 0
    li s5, 0                     # broj tokena za eksperta 1
    li s2, 0                     # token t
    li s6, SC
top:
    flw f1, 0(s6)
    flw f2, 4(s6)
    slli t1, s2, 6               # pomeraj reda u X: t * 64
    slli t2, s2, 7               # pomeraj reda u Y: t * 128
    flt.s t0, f1, f2
    bnez t0, e1
    slli t3, s4, 2
    li t4, TABX
    add t4, t4, t3
    sw t1, 0(t4)
    li t4, TABY
    add t4, t4, t3
    sw t2, 0(t4)
    addi s4, s4, 1
    j nexttok
e1:
    slli t3, s5, 2
    li t4, TABX+0x100
    add t4, t4, t3
    sw t1, 0(t4)
    li t4, TABY+0x100
    add t4, t4, t3
    sw t2, 0(t4)
    addi s5, s5, 1
nexttok:
    addi s6, s6, 8
    addi s2, s2, 1
    li t0, T
    blt s2, t0, top

    # --- slanje: za eksperta e, zaglavlje (broj tokena) + redovi, u INBOX polja e+1
    li t0, X                     # td3: jedan red X (blok za sakupljanje)
    TD.SET td3, t0, base
    li t0, 1
    TD.SET td3, t0, rows
    TD.SET td4, t0, rows         # td4: tabela pomeraja (par td3/td4)
    li t0, 64
    TD.SET td3, t0, cols
    TD.SET td3, t0, stride
    li t0, FP8
    TD.SET td3, t0, dt
    li t0, U32
    TD.SET td4, t0, dt
    li t0, 4096
    TD.SET td4, t0, stride
    li s2, 0                     # ekspert e
    mv s7, s4                    # broj tokena za tekuceg eksperta
send:
    slli t5, s2, 12              # e * 0x1000
    li t0, SEND
    add s8, t0, t5               # s8 = bafer za slanje eksperta e
    sw s7, 0(s8)                 # zaglavlje: broj tokena
    beqz s7, sendhdr
    slli t6, s2, 8
    li t0, TABX
    add t0, t0, t6
    TD.SET td4, t0, base
    TD.SET td4, s7, cols
    addi t0, s8, 64              # td5: odrediste sakupljanja, n x 64
    TD.SET td5, t0, base
    TD.SET td5, s7, rows
    li t0, 64
    TD.SET td5, t0, cols
    TD.SET td5, t0, stride
    li t0, FP8
    TD.SET td5, t0, dt
    DMA.GATHER td5, td3, s=2
    SEM.WAIT sem2
sendhdr:
    TD.SET td6, s8, base         # td6: zaglavlje + redovi, (n+1) x 64 bajta
    addi t0, s7, 1
    TD.SET td6, t0, rows
    li t0, 64
    TD.SET td6, t0, cols
    TD.SET td6, t0, stride
    li t0, FP8
    TD.SET td6, t0, dt
    addi t1, s2, 1               # ciljno polje e+1
    li t0, TSTRIDE
    mul t0, t0, t1
    li t2, INBOX
    add t0, t0, t2
    TD.SET td7, t0, base         # td7: INBOX u polju e+1
    li t0, RB
    TD.SET td7, t0, basehi
    addi t0, s7, 1
    TD.SET td7, t0, rows
    li t0, 64
    TD.SET td7, t0, cols
    TD.SET td7, t0, stride
    li t0, FP8
    TD.SET td7, t0, dt
    NOC.SEND td7, td6, s=1       # na kraju: sem1 += 1 na polju e+1
    mv s7, s5
    addi s2, s2, 1
    li t0, 2
    blt s2, t0, send

    # --- prijem rezultata i vracanje redova na mesto tokena
    SEM.WAIT sem3                # odgovor eksperta 0
    SEM.WAIT sem3                # odgovor eksperta 1
    li t0, Y                     # td1: jedan red Y (blok za razbacivanje), BF16
    TD.SET td1, t0, base
    li t0, 1
    TD.SET td1, t0, rows
    TD.SET td2, t0, rows         # td2: tabela pomeraja Y (par td1/td2)
    li t0, 64
    TD.SET td1, t0, cols
    li t0, 128
    TD.SET td1, t0, stride
    li t0, BF16
    TD.SET td1, t0, dt
    li t0, U32
    TD.SET td2, t0, dt
    li t0, 4096
    TD.SET td2, t0, stride
    li t0, 64
    TD.SET td0, t0, cols
    li t0, 128
    TD.SET td0, t0, stride
    li t0, BF16
    TD.SET td0, t0, dt
    li s2, 0
    mv s7, s4
scat:
    beqz s7, nextscat
    slli t6, s2, 8
    li t0, TABY
    add t0, t0, t6
    TD.SET td2, t0, base
    TD.SET td2, s7, cols
    slli t5, s2, 12
    li t0, INBOX
    add t0, t0, t5
    TD.SET td0, t0, base         # td0: odgovor eksperta e, n x 64 BF16
    TD.SET td0, s7, rows
    DMA.SCATTER td1, td0, s=4
    SEM.WAIT sem4
nextscat:
    mv s7, s5
    addi s2, s2, 1
    li t0, 2
    blt s2, t0, scat
    FENCE.ACC
    wfi
