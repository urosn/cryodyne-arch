# 9.3 (v0.3) Gated DeltaNet: T tokena jedne glave jednom asinhronom instrukcijom STU.GDN.
# Stanje se cita iz SRAM-a i upisuje nazad jednom po instrukciji (jedan prolaz kroz redove S),
# bez STU.LD/STU.ST. Domacin: td0 = S (FP16, D x D), td1/td2/td3 = K, V, Q (BF16, T x D),
# td4 = O (FP32, T x D), td5 = kapije (FP32, T x 2: alfa, beta).
    STU.GDN td0, td5, s=1         # td0..td4 = S, K, V, Q, O
    SEM.WAIT sem1                 # jezgro je slobodno dok STU radi; ovde samo ceka kraj
    wfi
