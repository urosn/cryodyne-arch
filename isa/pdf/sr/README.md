# Serbian translation of the 0.3.5 spec (task 12)

`build_v035_sr.py` is generated from `build_v035.py`: every visible string literal is replaced by its Serbian
(ekavian) translation. Pass 1: `sr_extract.py` lists string units, `t00.txt`–`t06.txt` hold the translations by
unit id, `sr_apply.py` writes `build_v035_sr.py`. Pass 2: `sr_extract2.py` / `p2.txt` / `sr_apply2.py` catch
short table cells and add `SRMAP` for strings that come from `results_v032.json`. Drawings: `drawings_sr.py`
(from `drawings_en.py`). The scripts use paths under /tmp/work; adjust them before rerunning. Code listings and
identifiers stay in English.
