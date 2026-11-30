# Logo K1

Znak je tlocrt čipa K1 rev B: mreža 4 × 4 računska polja (compute tiles), memorijski ulazi
LPDDR5X PHY na gornjoj i donjoj ivici, a bočni kontakti levo (PCIe) i desno (veza čip–čip).
Sav tekst je pretvoren u putanje, pa logo ne zavisi od fontova. Sve varijante pravi
`./build.sh` (`gen_k1_logo.py` + `rsvg-convert` + ImageMagick); ručno se ne menjaju.

## Crvena (SWISS) — osnovna

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="k1-logo-dark.svg">
  <img alt="K1 logo, crvena" src="k1-logo-light.svg" width="480">
</picture>

## Plava („bluecollar“, kao plava varijanta sajta: `#2456A6`, na tamnom `#6FA3F2`)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="k1-logo-blue-dark.svg">
  <img alt="K1 logo, plava" src="k1-logo-blue-light.svg" width="480">
</picture>

## Fajlovi

Plava varijanta ima iste fajlove sa dodatkom `-blue` u imenu (npr. `k1-logo-blue-light.svg`).

| Fajl | Namena |
| --- | --- |
| `k1-logo-light.svg`, `k1-logo-dark.svg` | pun logo (znak + K1 + CRYODYNE™), za svetlu i tamnu podlogu |
| `k1-icon-light.svg`, `k1-icon-dark.svg` | samo znak čipa, sa okvirom i bočnim kontaktima |
| `k1-icon-512.png` | znak 512 × 512, npr. slika za deljenje (social preview) |
| `k1-favicon.svg` | pojednostavljen znak za favicon; sam menja boje po temi pregledača |
| `k1-favicon-light.svg`, `k1-favicon-dark.svg` | pojednostavljen znak, mreža 32 px, fiksne boje |
| `k1-favicon16-light.svg`, `k1-favicon16-dark.svg` | poseban raspored za 16 px, na celim pikselima |
| `k1-favicon.ico` | 16 + 32 + 48 px u jednom fajlu, za starije pregledače |
| `k1-favicon-32.png`, `k1-favicon-180.png` | PNG favicon i ikonica za iOS (apple-touch-icon, bela podloga) |

Pojednostavljen znak nema okvir ni bočne kontakte, jer se na 16–32 px ne vide. U verziji
od 16 px srednji razmak mreže je za piksel veći, što prati rev B: redovi 0–1 čitaju iz gornje
memorije, a redovi 2–3 iz donje.

Favicon na sajtu:

```html
<link rel="icon" href="/k1-favicon.svg" type="image/svg+xml">
<link rel="icon" href="/k1-favicon.ico" sizes="16x16 32x32 48x48">
<link rel="apple-touch-icon" href="/k1-favicon-180.png">
```
