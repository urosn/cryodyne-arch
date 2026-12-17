# 9.4 MoE, polje 0: usmerivac i razvrstavanje tokena po ekspertima (top-1, dva eksperta).
# 0.4.3 / 0.4.4 (revizija E, Xcry_Zsparse): razvrstavanje vektorski, VCMPLT + VCMPRS umesto skalarne petlje po tokenu;
# jedan spisak indeksa redova po ekspertu za DMA.GATHER i DMA.SCATTER (skalarna verzija: moe_router.s).
# Ekspert e radi na polju e+1. Tokeni putuju preko NoC-a, tezine eksperata ostaju na mestu.
# Domacin postavlja konstante: T (broj tokena), X, WR, SC, TABX, SEND, INBOX, Y (TABY se ne koristi).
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

    # --- top-1 vektorski (0.4.3, Xcry_Zsparse): poredjenje ocena na VPU-u, VCMPRS pravi spisak tokena
    # po ekspertu (indeksi redova, U32). Isti spisak sluzi za DMA.GATHER redova X i za DMA.SCATTER redova Y,
    # jer tabela sa layout bit1 = 1 nosi indekse redova (pomeraj = indeks x korak bloka).
    li t0, SC                    # td3: kolona 0 ocena, T x 1, korak 8 bajtova
    TD.SET td3, t0, base
    addi t0, t0, 4               # td4: kolona 1 ocena
    TD.SET td4, t0, base
    li t0, T
    TD.SET td3, t0, rows
    TD.SET td4, t0, rows
    li t0, 1
    TD.SET td3, t0, cols
    TD.SET td4, t0, cols
    li t0, 8
    TD.SET td3, t0, stride
    TD.SET td4, t0, stride
    li t0, FP32
    TD.SET td3, t0, dt
    TD.SET td4, t0, dt
    li t0, TABX                  # td5: spisak tokena eksperta 0, td6: eksperta 1 (U32, do 64)
    TD.SET td5, t0, base
    addi t0, t0, 0x100
    TD.SET td6, t0, base
    li t0, 1
    TD.SET td5, t0, rows
    TD.SET td6, t0, rows
    li t0, 64
    TD.SET td5, t0, cols
    TD.SET td6, t0, cols
    li t0, 256
    TD.SET td5, t0, stride
    TD.SET td6, t0, stride
    li t0, U32
    TD.SET td5, t0, dt
    TD.SET td6, t0, dt
    fli f3, 1.0
    VBCAST v7, f3
    li s4, 0                     # broj tokena za eksperta 0
    li s5, 0                     # broj tokena za eksperta 1
    li s2, 0                     # prvi token komada od najvise 64
top:
    li t0, T
    sub t0, t0, s2
    VSETVL t1, t0
    VLD v1, td3, s2
    VLD v2, td4, s2
    VCMPLT v0, v1, v2            # ekspert 1 kad je ocena 0 < ocena 1 (kao flt.s u skalarnoj verziji)
    VCMPRS s5, td6, s2
    VSUB v0, v7, v0              # ekspert 0: ostali tokeni (i NaN, kao u skalarnoj verziji)
    VCMPRS s4, td5, s2
    add s2, s2, t1
    li t0, T
    blt s2, t0, top
    li t0, 64
    VSETVL x0, t0

    # --- slanje: za eksperta e, zaglavlje (broj tokena) + redovi, u INBOX polja e+1
    li t0, X                     # td3: jedan red X (blok za sakupljanje)
    TD.SET td3, t0, base
    li t0, 1
    TD.SET td3, t0, rows
    TD.SET td4, t0, rows         # td4: spisak tokena (par td3/td4), indeksi redova
    li t0, 64
    TD.SET td3, t0, cols
    TD.SET td3, t0, stride
    li t0, FP8
    TD.SET td3, t0, dt
    li t0, U32
    TD.SET td4, t0, dt
    li t0, 4096
    TD.SET td4, t0, stride
    li t0, 2                     # layout bit1: indeksi redova (Xcry_Zsparse), pomeraj = indeks x 64
    TD.SET td4, t0, layout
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
    TD.SET td2, t0, rows         # td2: isti spisak tokena (par td1/td2), pomeraj = indeks x 128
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
    li t0, 2
    TD.SET td2, t0, layout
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
    li t0, TABX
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
