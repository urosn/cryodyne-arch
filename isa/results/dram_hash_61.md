# Task 61: LPDDR5X controller hashing (xcrysim mesh model, cycles)

`uniform`: 1/8 of the bytes on each controller (xcrysim until now). `none`: controller = offset[10:8] (8 x 256 B interleave, as the RTL). `xor`: offset[10:8] ^ offset[13:11] ^ offset[16:14].

| Case | uniform | none | xor |
| --- | ---: | ---: | ---: |
| 1 tile, 64 KB contiguous | 313 | 313 | 313 |
| 1 tile, 64 rows x 256 B, stride 2 KB | 121 | 146 | 121 |
| 1 tile, 64 rows x 256 B, stride 16 KB | 121 | 146 | 121 |
| 1 tile, 64 rows x 1 KB, stride 4 KB | 313 | 313 | 313 |
| 24 tiles, 16 KB contiguous each | 394 | 394 | 394 |
| 24 tiles, 16 rows x 256 B, stride 2 KB, tile offset 256 B | 151 | 147 | 151 |
