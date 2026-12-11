# Xcry 4-tile FPGA build for the Alveo V80 (task 20l). NOT RUN: written without Vivado or a V80 at hand.
#   vivado -mode batch -source build.tcl -tclargs [aved_bd.tcl]
# Without an argument: synthesis of xcry_fpga_top alone (out-of-context), which checks that the RTL maps and gives
# utilisation and timing estimates. With the AVED block design script as argument (the V80 shell: CIPS, CPM5 QDMA,
# HBM through the NoC, see README.md): full design, implementation and PDI.
set here [file dirname [file normalize [info script]]]
source [file join $here files.tcl]
set PART   xcv80-lsva4737-2MHP-e-S
set TOP    xcry_v80_wrap
set CLK_NS 10.0                       ;# 100 MHz first target, see README.md
set OUT    [file join $here build]
file mkdir $OUT

create_project -force xcry_v80 [file join $OUT proj] -part $PART
add_files -norecurse [xcry_files]
set_property verilog_define {SYNTHESIS} [current_fileset]
set_property generic {DEPTH=1280 TILES=64'h0C3 MXM=64'h003} [current_fileset]
add_files -fileset constrs_1 -norecurse [file join $here xcry_v80.xdc]

if {[llength $argv] == 0} {
  set_property top $TOP [current_fileset]
  synth_design -top $TOP -part $PART -mode out_of_context -flatten_hierarchy rebuilt
  create_clock -name clk -period $CLK_NS [get_ports clk]
  report_utilization -hierarchical -hierarchical_depth 4 -file [file join $OUT util_ooc.rpt]
  report_timing_summary -max_paths 20 -file [file join $OUT timing_ooc.rpt]
  puts "Xcry: out-of-context synthesis done, see $OUT"
  return
}

# full design: the AVED block design plus the Xcry part (v80_bd.tcl)
source [lindex $argv 0]
source [file join $here v80_bd.tcl]
xcry_add_to_bd $CLK_NS
validate_bd_design
save_bd_design
set bd [get_files *.bd]
generate_target all $bd
make_wrapper -files $bd -top -import
set_property top [file rootname [file tail $bd]]_wrapper [current_fileset]
launch_runs synth_1 -jobs 16
wait_on_run synth_1
launch_runs impl_1 -to_step write_device_image -jobs 16
wait_on_run impl_1
open_run impl_1
report_utilization -hierarchical -hierarchical_depth 4 -file [file join $OUT util.rpt]
report_timing_summary -max_paths 50 -file [file join $OUT timing.rpt]
puts "Xcry: PDI in [get_property DIRECTORY [get_runs impl_1]]"
