# Xcry 4-tile build on the V80 (task 20l). NOT RUN. The clock comes from the block design (clk_wizard output on the
# CIPS PL reference clock), so Vivado derives it; only the reset synchroniser and the design-wide rules are here.
# The design is one clock domain: every Xcry register is on clk (see results/lint_cdc_20m.md).
set_false_path -to [get_cells -hier -filter {NAME =~ *xcry*/rst_reg}]
# 64 x 64 array: the a/w operand shift chains run along the array; keep them in place (no retiming across PEs)
set_property KEEP_HIERARCHY SOFT [get_cells -hier -filter {REF_NAME == xcry_pe}]
