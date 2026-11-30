#!/usr/bin/env sh
# Pravi sve varijante loga K1 (SVG + PNG + ICO). Potrebno: python3 + fontTools, rsvg-convert, ImageMagick.
set -e
cd "$(dirname "$0")"
python3 gen_k1_logo.py .
for s in "" "-blue"; do
  rsvg-convert -w 512 "k1-icon$s-light.svg" -o "k1-icon$s-512.png"
  rsvg-convert -w 16 -h 16 "k1-favicon16$s-light.svg" -o "/tmp/k1-fav$s-16.png"
  for n in 32 48 180; do
    rsvg-convert -w $n -h $n "k1-favicon$s-light.svg" -o "/tmp/k1-fav$s-$n.png"
  done
  cp "/tmp/k1-fav$s-32.png" "k1-favicon$s-32.png"
  # 180 px (apple-touch-icon) dobija belu podlogu i rub, jer iOS ne prikazuje providnost
  convert "/tmp/k1-fav$s-180.png" -resize 140x140 -background white -gravity center -extent 180x180 "k1-favicon$s-180.png"
  convert "/tmp/k1-fav$s-16.png" "/tmp/k1-fav$s-32.png" "/tmp/k1-fav$s-48.png" "k1-favicon$s.ico"
done
