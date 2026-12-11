# Xcry 4-tile build on the V80 (task 20l): adds xcry_v80_wrap (xcry_fpga_top with named AXI ports) to the V80 shell's block design. NOT RUN.
# The shell (CIPS with the PS, CPM5 PCIe + QDMA, HBM and the NoC) is AMD's AVED design for the V80; its script
# makes the block design, this one adds:
#   - xcry_v80_wrap as a module reference,
#   - a clocking wizard (100 MHz by default) and a reset block for it,
#   - the host AXI4-Lite slave on a PCIe BAR (through a SmartConnect on a free AXI master of the shell),
#   - the 8 AXI4 memory masters on 8 NoC slave ports of a new axi_noc instance that reaches HBM
#     (memory controller ports 0..7 -> HBM pseudo channels; AXI address = DRAM offset + XCRY_DRAM_BASE).
# The names of the shell's cells differ between AVED releases: set these four before sourcing.
if {![info exists XCRY_AXIL_MASTER]} { set XCRY_AXIL_MASTER cips/M_AXI_FPD }      ;# AXI master on the PCIe BAR path
if {![info exists XCRY_REF_CLK]}     { set XCRY_REF_CLK cips/pl0_ref_clk }        ;# PL reference clock
if {![info exists XCRY_EXT_RESET]}   { set XCRY_EXT_RESET cips/pl0_resetn }       ;# active-low reset
if {![info exists XCRY_DRAM_BASE]}   { set XCRY_DRAM_BASE 0x4000000000 }          ;# HBM window in the NoC map

proc xcry_add_to_bd {clk_ns} {
  global XCRY_AXIL_MASTER XCRY_REF_CLK XCRY_EXT_RESET XCRY_DRAM_BASE
  set mhz [expr {1000.0 / $clk_ns}]
  create_bd_cell -type module -reference xcry_v80_wrap xcry
  set_property -dict [list CONFIG.DRAM_BASE $XCRY_DRAM_BASE CONFIG.TILES {0x0C3} CONFIG.MXM {0x003}] [get_bd_cells xcry]

  create_bd_cell -type ip -vlnv xilinx.com:ip:clk_wizard:* xcry_clk
  set_property -dict [list CONFIG.CLKOUT_USED {true,false,false,false,false,false,false} CONFIG.CLKOUT_REQUESTED_OUT_FREQUENCY [format "%.3f" $mhz] CONFIG.USE_LOCKED {true}] [get_bd_cells xcry_clk]
  create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:* xcry_rst
  connect_bd_net [get_bd_pins $XCRY_REF_CLK] [get_bd_pins xcry_clk/clk_in1]
  connect_bd_net [get_bd_pins xcry_clk/clk_out1] [get_bd_pins xcry/clk] [get_bd_pins xcry_rst/slowest_sync_clk]
  connect_bd_net [get_bd_pins xcry_clk/locked] [get_bd_pins xcry_rst/dcm_locked]
  connect_bd_net [get_bd_pins $XCRY_EXT_RESET] [get_bd_pins xcry_rst/ext_reset_in]
  connect_bd_net [get_bd_pins xcry_rst/peripheral_aresetn] [get_bd_pins xcry/rst_n]

  # host: shell AXI master -> SmartConnect (clock crossing) -> xcry AXI4-Lite
  create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect:* xcry_sc
  set_property -dict [list CONFIG.NUM_SI {1} CONFIG.NUM_MI {1} CONFIG.NUM_CLKS {2}] [get_bd_cells xcry_sc]
  connect_bd_intf_net [get_bd_intf_pins $XCRY_AXIL_MASTER] [get_bd_intf_pins xcry_sc/S00_AXI]
  connect_bd_intf_net [get_bd_intf_pins xcry_sc/M00_AXI] [get_bd_intf_pins xcry/s_axil]
  connect_bd_net [get_bd_pins xcry_clk/clk_out1] [get_bd_pins xcry_sc/aclk1]
  connect_bd_net [get_bd_pins [file dirname $XCRY_AXIL_MASTER]/m_axi_fpd_aclk] [get_bd_pins xcry_sc/aclk]
  connect_bd_net [get_bd_pins xcry_rst/interconnect_aresetn] [get_bd_pins xcry_sc/aresetn]

  # memory: 8 AXI4 masters -> NoC -> HBM (one HBM pseudo channel pair per port)
  create_bd_cell -type ip -vlnv xilinx.com:ip:axi_noc:* xcry_noc
  set_property -dict [list CONFIG.NUM_SI {8} CONFIG.NUM_MI {0} CONFIG.NUM_HBM_BLI {0} CONFIG.NUM_CLKS {1}] [get_bd_cells xcry_noc]
  for {set k 0} {$k < 8} {incr k} {
    set_property -dict [list CONFIG.CONNECTIONS [list HBM[expr {2 * $k}]_PORT0 {read_bw {12000} write_bw {12000}}] CONFIG.CATEGORY {pl}] [get_bd_intf_pins xcry_noc/S0${k}_AXI]
    connect_bd_intf_net [get_bd_intf_pins xcry/m${k}_axi] [get_bd_intf_pins xcry_noc/S0${k}_AXI]
  }
  connect_bd_net [get_bd_pins xcry_clk/clk_out1] [get_bd_pins xcry_noc/aclk0]
  assign_bd_address
}
