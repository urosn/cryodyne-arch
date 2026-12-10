# 9.2 Korak dekodiranja atencije (GQA): G upitnih glava deli jednu KV glavu.
# KV kes je u LPDDR5X u stranicama od 16 tokena; tabele stranica su u lokalnom SRAM-u.
# Obrada ide po komadima od 64 tokena (4 stranice), sa "online" softmax-om (kao FlashAttention).
# Domacin postavlja konstante adresa (Q, KTAB, VTAB, ..., OUT), KPOOL, VPOOL i G, D, NCH.
# Pocetno stanje: MROW = -inf, LROW = 0, OACC = 0.
.equ FP32, 0
.equ BF16, 1
.equ FP8, 3
.equ U32, 8

    li t0, 16                     # 0.3: VPU ima 64 trake; ovaj program je pisan za 16
    VSETVL t0, t0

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

    fli f1, 1/sqrt(D)             # skala ocena
    li s2, 0                      # s2 = redni broj komada
chunk:
    slli t1, s2, 4                # 4 unosa po 4 bajta
    li t0, KTAB                   # td2: tabela stranica K za ovaj komad (par td1/td2)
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
    TD.SET td5, t0, layout        # obican raspored za sakupljanje
    DMA.GATHER td5, td1, s=1      # K: 4 stranice -> BUFK
    DMA.GATHER td6, td3, s=2      # V: 4 stranice -> BUFV
    li t0, 1
    TD.SET td5, t0, layout        # isti blok citan kao K^T (raspored T)

    MX0.LDW td5, w=1              # tezine niza = K^T (d x tokeni)
    MX0.SWAP
    MX0.ZERO acc0
    MX0.MM acc0, td0              # ocene = Q K^T, G x 64
    li t0, 64                     # epilog: skala 1/sqrt(D)
    MX0.CFG t0, f1
    li t0, SBUF                   # td7: ocene u FP32
    TD.SET td7, t0, base
    li t0, G
    TD.SET td7, t0, rows
    li t0, 64
    TD.SET td7, t0, cols
    li t0, 256
    TD.SET td7, t0, stride
    li t0, FP32
    TD.SET td7, t0, dt
    MX0.ST td7, acc0, s=3
    SEM.WAIT sem3

    li t0, PBUF                   # td2 je sada slobodan: P u FP8
    TD.SET td2, t0, base
    li t0, G
    TD.SET td2, t0, rows
    li t0, 64
    TD.SET td2, t0, cols
    TD.SET td2, t0, stride
    li t0, FP8
    TD.SET td2, t0, dt

    li s4, 0                      # red (glava)
    li s5, 0                      # indeks elementa = red * 64
    li s6, MROW
    li s7, LROW
    li s8, AROW
row:
    VLD v0, td7, s5
    addi t1, s5, 16
    VLD v1, td7, t1
    addi t1, s5, 32
    VLD v2, td7, t1
    addi t1, s5, 48
    VLD v3, td7, t1
    VMAX v4, v0, v1
    VMAX v5, v2, v3
    VMAX v4, v4, v5
    VREDMAX f2, v4                # najveca ocena u komadu
    flw f3, 0(s6)                 # dosadasnji maksimum
    fmax.s f4, f3, f2             # novi maksimum
    fsub.s f5, f3, f4
    VBCAST v6, f5
    VEXP v6, v6
    VREDMAX f6, v6                # alfa = exp(m_staro - m_novo)
    VSUB.F v0, v0, f4
    VEXP v0, v0
    VSUB.F v1, v1, f4
    VEXP v1, v1
    VSUB.F v2, v2, f4
    VEXP v2, v2
    VSUB.F v3, v3, f4
    VEXP v3, v3
    VADD v4, v0, v1
    VADD v5, v2, v3
    VADD v4, v4, v5
    VREDSUM f7, v4
    flw f8, 0(s7)                 # l = l * alfa + suma
    fmul.s f8, f8, f6
    fadd.s f8, f8, f7
    fsw f8, 0(s7)
    fsw f4, 0(s6)
    fsw f6, 0(s8)
    VST v0, td2, s5               # P u FP8
    addi t1, s5, 16
    VST v1, td2, t1
    addi t1, s5, 32
    VST v2, td2, t1
    addi t1, s5, 48
    VST v3, td2, t1
    addi s5, s5, 64
    addi s6, s6, 4
    addi s7, s7, 4
    addi s8, s8, 4
    addi s4, s4, 1
    li t2, G
    blt s4, t2, row

    MX0.LDW td6, w=2              # tezine niza = V (tokeni x d)
    MX0.SWAP
    MX0.ZERO acc1
    MX0.MM acc1, td2              # P V
    li t0, 0
    MX0.CFG t0, f0
    li t0, OBUF                   # td4 je slobodan: P V u FP32
    TD.SET td4, t0, base
    li t0, G
    TD.SET td4, t0, rows
    li t0, 64
    TD.SET td4, t0, cols
    li t0, 256
    TD.SET td4, t0, stride
    li t0, FP32
    TD.SET td4, t0, dt
    MX0.ST td4, acc1, s=4
    SEM.WAIT sem4

    li t0, OACC                   # td7: zbirni izlaz (isti oblik kao ocene)
    TD.SET td7, t0, base
    li s4, 0
    li s5, 0
    li s8, AROW
orow:
    flw f6, 0(s8)
    li s9, 0
ocol:
    add t1, s5, s9
    VLD v0, td7, t1               # O = O * alfa + PV
    VMUL.F v0, v0, f6
    VLD v1, td4, t1
    VADD v0, v0, v1
    VST v0, td7, t1
    addi s9, s9, 16
    li t2, 64
    blt s9, t2, ocol
    addi s5, s5, 64
    addi s8, s8, 4
    addi s4, s4, 1
    li t2, G
    blt s4, t2, orow

    addi s2, s2, 1
    li t2, NCH
    blt s2, t2, chunk

    li t0, OUT                    # td2: izlaz u BF16
    TD.SET td2, t0, base
    li t0, 128
    TD.SET td2, t0, stride
    li t0, BF16
    TD.SET td2, t0, dt
    li s4, 0
    li s5, 0
    li s7, LROW
frow:
    flw f8, 0(s7)
    fli f9, 1.0
    fdiv.s f9, f9, f8             # 1 / l
    li s9, 0
fcol:
    add t1, s5, s9
    VLD v0, td7, t1
    VMUL.F v0, v0, f9
    VST v0, td2, t1
    addi s9, s9, 16
    li t2, 64
    blt s9, t2, fcol
    addi s5, s5, 64
    addi s7, s7, 4
    addi s4, s4, 1
    li t2, G
    blt s4, t2, frow
    FENCE.ACC
    wfi
