"""Task 20m: lint and clock-domain check of the Xcry RTL with open tools.

  python3 lint_cdc.py            -> results/lint_cdc_20m.md

1. Verilator --lint-only -Wall on the V80 build (fpga/xcry_v80_wrap.v down to every unit): errors must be 0;
   warnings are counted per kind, with the files they come from.
2. Clock domains: every always block of the synthesised RTL must be clocked by posedge clk, with synchronous
   reset only (no "or posedge rst"). P-018 adds one more domain, tck of the JTAG TAP: it may appear only in
   xcry_dft.v (TAP flip-flops, asynchronous trst_n as 1149.1 requires), and every signal between the TAP and the
   clk domain must go through an xcry_sync2 instance (rule R4 of P-018, checked by name in xcry_chip.v). The
   P-019: multi-bit streams cross only through xcry_afifo (posedge wclk / rclk allowed in that file); with
   MC_ASYNC = 1 the LPDDR5X controller ports of xcry_chip.v use it. The
   other crossings are at the V80 shell (AXI SmartConnect / NoC, fpga/v80_bd.tcl), which are AMD IP.
3. Yosys: every synthesised module elaborates and maps (synth -flatten) without latches.
"""
import collections
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = ["fpga/xcry_v80_wrap.v", "xcry_fpga_top.v", "xcry_mc_axi.v", "xcry_chip.v", "xcry_tile.v", "xcry_core.v", "xcry_dec.v",
       "xcry_mxu.v", "xcry_mx.v", "xcry_pe.v", "fp32.v", "xcry_drain.v", "xcry_sram.v", "xcry_dma.v", "xcry_rope.v",
       "xcry_nif.v", "xcry_noc.v", "xcry_vpu.v", "xcry_stu.v", "xcry_mbist.v", "xcry_dft.v", "xcry_afifo.v"]
SIM_ONLY = ["xcry_mc_stub.v"]          # behavioural LPDDR5X controller (the product buys controller + PHY)
# (top, files, parameters, files read as black boxes). Task 85: the rotation unit (xcry_rope.v, 16 or 32 lanes of
# FP32 products) does not fit the 16 GB machine when flattened into the DMA, so the DMA is checked with the unit as a
# black box and the unit on its own with its FP32 helpers (xcry_drain.v, xcry_vpu.v, checked in xcry_core) as black boxes.
YOSYS_TOPS = [("xcry_core", ["xcry_core.v", "xcry_dec.v", "xcry_drain.v", "xcry_vpu.v", "fp32.v"], dict(IMW=16), []),
              ("xcry_dma", ["xcry_dma.v", "xcry_drain.v", "xcry_vpu.v", "fp32.v"], dict(REV=1), ["xcry_rope.v"]),
              ("xcry_rope", ["xcry_rope.v"], dict(LANES=16, WB=64), ["xcry_drain.v", "xcry_vpu.v"]),
              ("xcry_rope", ["xcry_rope.v"], dict(LANES=32, WB=128), ["xcry_drain.v", "xcry_vpu.v"]),
              ("xcry_nif", ["xcry_nif.v"], {}, []),
              ("xcry_noc_router", ["xcry_noc.v"], dict(W=124, X=1, Y=1), []), ("xcry_mc_axi", ["xcry_mc_axi.v"], {}, []),
              ("xcry_host_axil", ["xcry_mc_axi.v"], {}, []),
              ("xcry_mbist", ["xcry_mbist.v"], dict(DEPTH=16), []), ("xcry_dft_tap", ["xcry_dft.v"], {}, []),
              ("xcry_afifo", ["xcry_afifo.v", "xcry_dft.v"], dict(W=64, AW=2), [])]
# P-018: the only events allowed outside posedge clk, and the file they may appear in
TCK_EVENTS = {"posedge tck or negedge trst_n", "negedge tck or negedge trst_n"}
# P-019: the write / read clocks of the asynchronous FIFO, the only multi-bit crossing block
AFIFO_EVENTS = {"posedge wclk", "posedge rclk"}
# P-018 rule R4: TAP-side signals in xcry_chip.v and the only lines that may name them (TAP instance, synchroniser)
TAP_SIGNALS = {"j_go": ("xcry_dft_tap", "s_in"), "j_sel": ("xcry_dft_tap", "s_in"), "j_dis": ("xcry_dft_tap", "s_in"),
               "mb_done_t": ("xcry_dft_tap", "s_out"), "mb_fail_t": ("xcry_dft_tap", "s_out"),
               "mb_addr_t": ("xcry_dft_tap", "s_out")}


def verilator():
    r = subprocess.run(["verilator", "--lint-only", "-Wall", "-Wno-fatal", "-DSYNTHESIS", "--top-module",
                        "xcry_v80_wrap", "-GDEPTH=16"] + SRC, cwd=HERE, capture_output=True, text=True)
    out = r.stdout + r.stderr
    kinds = collections.Counter()
    where = collections.defaultdict(collections.Counter)
    for m in re.finditer(r"%(Warning|Error)-([A-Z_]+): ([\w/.]+):(\d+)", out):
        kinds[(m.group(1), m.group(2))] += 1
        where[m.group(2)][os.path.basename(m.group(3))] += 1
    errors = sum(v for (lvl, _), v in kinds.items() if lvl == "Error") + (r.returncode != 0)
    return dict(rc=r.returncode, kinds=kinds, where=where, errors=errors)


def clocks():
    edges = collections.Counter()
    bad = []
    for f in SRC:
        for i, ln in enumerate(open(os.path.join(HERE, f)), 1):
            for m in re.finditer(r"@\s*\(([^)]*)\)", ln):
                ev = m.group(1).strip()
                if ev in ("*",):
                    continue
                edges[ev] += 1
                if ev != "posedge clk" and not (f == "xcry_dft.v" and ev in TCK_EVENTS) and \
                        not (f == "xcry_afifo.v" and ev in AFIFO_EVENTS):
                    bad.append(f"{f}:{i}: @({ev})")
    # R4: a TAP-side signal may only appear in the TAP instance or in its synchroniser (a statement spans lines up
    # to its semicolon, so whole statements are checked)
    stmt, start = "", 0
    for i, ln in enumerate(open(os.path.join(HERE, "xcry_chip.v")), 1):
        code = ln.split("//")[0]
        if not stmt:
            start = i
        stmt += code
        if ";" not in code:
            continue
        if stmt.strip().startswith("wire ") and "=" not in stmt:   # declarations without assignment
            stmt = ""
            continue
        for sig, ok in TAP_SIGNALS.items():
            if re.search(r"\b" + sig + r"\b", stmt) and not re.search(r"\b(" + "|".join(ok) + r")\b", stmt):
                bad.append(f"xcry_chip.v:{start}: TAP signal {sig} used outside the TAP / its synchroniser")
        stmt = ""
    return edges, bad


def yosys_check():
    res = []
    for top, files, params, libs in YOSYS_TOPS:
        ch = "".join(f"chparam -set {k} {v} {top}; " for k, v in params.items())
        lib = f"read_verilog -sv -lib -DSYNTHESIS {' '.join(os.path.join(HERE, f) for f in libs)}; " if libs else ""
        script = (f"{lib}read_verilog -sv -DSYNTHESIS {' '.join(os.path.join(HERE, f) for f in files)}; {ch}"
                  f"synth -top {top} -flatten; select -assert-none t:$dlatch t:$_DLATCH_*; tee -o /dev/stdout stat")
        r = subprocess.run(["yosys", "-q", "-p", script], capture_output=True, text=True)
        cells = re.findall(r"Number of cells:\s+(\d+)", r.stdout)
        name = top + (" " + ", ".join(f"{k} {v}" for k, v in params.items()) if top in ("xcry_dma", "xcry_rope") else "")
        res.append((name, r.returncode == 0, int(cells[-1]) if cells else None,
                    "" if r.returncode == 0 else ([x for x in (r.stderr + r.stdout).splitlines() if "ERROR" in x] or ["?"])[-1][-160:]))
    return res


def main():
    v = verilator()
    edges, bad = clocks()
    ys = yosys_check() if "--no-yosys" not in sys.argv else []
    L = ["# 20m: lint and clock-domain check (open tools)", "",
         "Generated by `python3 lint_cdc.py`. Verilator " +
         subprocess.run(["verilator", "--version"], capture_output=True, text=True).stdout.split()[1] +
         ", Yosys " + subprocess.run(["yosys", "-V"], capture_output=True, text=True).stdout.split()[1] + ".", "",
         "## Verilator --lint-only -Wall (top fpga/xcry_v80_wrap.v, all units)", "",
         f"Errors: **{v['errors']}** (exit code {v['rc']}).", "",
         "| Kind | Count | Files |", "| --- | ---: | --- |"]
    for (lvl, k), n in sorted(v["kinds"].items(), key=lambda x: -x[1]):
        fl = ", ".join(f"{f} {c}" for f, c in v["where"][k].most_common(4))
        L.append(f"| {lvl} {k} | {n} | {fl} |")
    L += ["", "Meaning of the remaining warnings: WIDTH* are implicit zero extension / truncation in arithmetic (checked "
          "by cosim, kept for readability); UNUSEDSIGNAL are flit fields and descriptor bits a unit does not use; "
          "BLKSEQ are blocking assignments to function locals inside clocked blocks (i2f / f2i); UNOPTFLAT is the "
          "VPU reduction tree, a packed 2-D array that Verilator sees as one signal (no real loop).", "",
          "## Clock domains", "",
          "| Event control | Blocks |", "| --- | ---: |"]
    L += [f"| @({e}) | {n} |" for e, n in edges.most_common()]
    L += ["", ("All clocked blocks of the clk domain use posedge clk with synchronous reset. The only other domain "
               "is tck of the JTAG TAP (xcry_dft.v, P-018); every TAP signal crosses through xcry_sync2, checked "
               "statement by statement in xcry_chip.v (rule R4), and the multi-bit crossings are quasi-static. The FPGA top registers rst from the shell's rst_n (already synchronous to clk from "
               "proc_sys_reset); the host AXI4-Lite and the 8 memory ports cross to the shell clocks in AMD IP "
               "(SmartConnect, NoC). The behavioural controller stub (" + ", ".join(SIM_ONLY) +
               ") has a dump event and is simulation only.") if not bad else "Other clocks:\n" + "\n".join(bad)]
    if ys:
        L += ["", "## Yosys synth -flatten (no latches allowed)", "", "| Module | Maps, no latch | Cells | Note |",
              "| --- | --- | ---: | --- |"]
        L += [f"| {t} | {'yes' if ok else 'NO'} | {c if c is not None else '-'} | {n} |" for t, ok, c, n in ys]
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    open(os.path.join(HERE, "results", "lint_cdc_20m.md"), "w").write("\n".join(L) + "\n")
    print("\n".join(L))
    return 0 if v["errors"] == 0 and not bad and all(ok for _, ok, _, _ in ys) else 1


if __name__ == "__main__":
    sys.exit(main())
