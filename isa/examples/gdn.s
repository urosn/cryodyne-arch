# 9.3 Gated DeltaNet: T tokena jedne glave, stanje 128 x 128 ostaje u STU.
#   S = alpha_t * S;  S = S + beta_t * (v_t - S k_t) k_t^T;  o_t = S q_t
# Domacin: td0 = stanje (FP16), td1/td2/td3 = k, v, q prvog tokena (BF16, 1 x D),
#          td4 = izlaz prvog tokena (FP32, 1 x D); a4 = niz alpha, a5 = niz beta (FP32);
#          konstante T, D.
    li t0, D*2                  # korak izmedju tokena za BF16 vektore
    li t1, D*4                  # korak za FP32 izlaz
    li s3, T
    STU.LD td0                  # stanje ulazi u jedinicu jednom
loop:
    flw f1, 0(a4)               # alpha_t
    flw f2, 0(a5)               # beta_t
    STU.SCALE f1
    STU.DELTA f2, td1, td2
    STU.QRY td4, td3
    TD.ADV td1, t0
    TD.ADV td2, t0
    TD.ADV td3, t0
    TD.ADV td4, t1
    addi a4, a4, 4
    addi a5, a5, 4
    addi s3, s3, -1
    bnez s3, loop
    STU.ST td0                  # stanje nazad u SRAM, u FP16
    wfi
