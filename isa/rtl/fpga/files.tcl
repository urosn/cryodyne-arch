# Xcry RTL sources of the FPGA build (task 20l). Paths relative to isa/rtl.
set XCRY_RTL [file normalize [file join [file dirname [info script]] ..]]
set XCRY_SRC {
  fpga/xcry_v80_wrap.v xcry_fpga_top.v xcry_mc_axi.v xcry_chip.v xcry_tile.v xcry_core.v xcry_dec.v xcry_mxu.v xcry_mx.v xcry_pe.v fp32.v
  xcry_drain.v xcry_sram.v xcry_dma.v xcry_rope.v xcry_nif.v xcry_noc.v xcry_vpu.v xcry_stu.v
}
proc xcry_files {} {
  global XCRY_RTL XCRY_SRC
  set out {}
  foreach f $XCRY_SRC { lappend out [file join $XCRY_RTL $f] }
  return $out
}
