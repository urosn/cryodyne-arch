# Greska iz nacrta 0.1 (primer 9.1): jedan bafer tezina, bez semafora "bafer slobodan".
# Drugi DMA.2D pise u bafer koji MX0.LDW jos cita. Simulator mora da prijavi trku.
# Domacin postavlja td1 (izvor u LPDDR5X) i td2 (bafer u SRAM-u).
    li t4, 4096
    DMA.2D td2, td1, s=1
    SEM.WAIT sem1               # cekamo da prvi blok stigne
    MX0.LDW td2                 # niz pocinje da cita bafer (64 takta)
    TD.ADV td1, t4
    DMA.2D td2, td1, s=1        # GRESKA: pise u isti bafer dok ga MX0.LDW cita
    SEM.WAIT sem1
    FENCE.ACC
    wfi
