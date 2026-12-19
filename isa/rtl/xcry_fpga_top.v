// Xcry 0.3.7 RTL (task 20l): FPGA top for the Alveo V80 (Versal): the chip with 4 tiles (0, 1, 6, 7: a 2 x 2
// block of the 6 x 4 mesh, so routing, controller placement and DMA address map stay as on the chip), each with
// VPU and STU, and MX0 on tiles 0 and 1 only (MXM: one 64 x 64 array maps to ~0.8 M LUTs, the XCV80 has 2.6 M);
// the 8 LPDDR5X controller ports as AXI4 masters (to HBM / DDR4 through the Versal NoC in the block design,
// fpga/v80_bd.tcl) and the host bus as an AXI4-Lite slave (PCIe BAR through QDMA).
module xcry_fpga_top #(parameter [63:0] TILES = 64'h0C3, parameter [63:0] MXM = 64'h003, parameter DEPTH = 1280, parameter [63:0] DRAM_BASE = 64'h0, parameter REV = 0) (
  input clk, input rst_n,
  // host AXI4-Lite
  input [11:0] s_awaddr, input s_awvalid, output s_awready, input [31:0] s_wdata, input s_wvalid, output s_wready,
  output [1:0] s_bresp, output s_bvalid, input s_bready, input [11:0] s_araddr, input s_arvalid, output s_arready,
  output [31:0] s_rdata, output [1:0] s_rresp, output s_rvalid, input s_rready,
  // 8 AXI4 masters (memory)
  output [8*64-1:0] m_awaddr, output [8*8-1:0] m_awlen, output [8*3-1:0] m_awsize, output [8*2-1:0] m_awburst,
  output [7:0] m_awvalid, input [7:0] m_awready, output [8*512-1:0] m_wdata, output [8*64-1:0] m_wstrb,
  output [7:0] m_wlast, output [7:0] m_wvalid, input [7:0] m_wready, input [8*2-1:0] m_bresp, input [7:0] m_bvalid,
  output [7:0] m_bready, output [8*64-1:0] m_araddr, output [8*8-1:0] m_arlen, output [8*3-1:0] m_arsize,
  output [8*2-1:0] m_arburst, output [7:0] m_arvalid, input [7:0] m_arready, input [8*512-1:0] m_rdata,
  input [8*2-1:0] m_rresp, input [7:0] m_rlast, input [7:0] m_rvalid, output [7:0] m_rready
);
  localparam NT = 24, FD = 1597 + NT, FR = 125 + NT, FA = 9 + NT;
  reg rst; always @(posedge clk) rst <= !rst_n;
  wire h_valid, h_we, h_ready, h_rvalid; wire [1:0] h_sel; wire [4:0] h_tile; wire [31:0] h_addr;
  wire [511:0] h_wdata, h_rdata; wire [NT-1:0] halted, busy, trap; wire [63:0] cycles;
  wire [8*FD-1:0] di, dout; wire [7:0] div_, dir, dov, dor; wire [8*FR-1:0] qi; wire [7:0] qiv, qir;
  wire [8*FA-1:0] ko; wire [7:0] kov, kor;
  xcry_chip #(.FULL(TILES), .PRESENT(TILES), .MC_STUB(0), .DEPTH(DEPTH), .MXM(MXM), .REV(REV)) chip (.clk(clk), .rst(rst),
    .h_valid(h_valid), .h_we(h_we), .h_sel(h_sel), .h_tile(h_tile), .h_addr(h_addr), .h_wdata(h_wdata),
    .h_ready(h_ready), .h_rvalid(h_rvalid), .h_rdata(h_rdata), .halted(halted), .busy(busy), .trap(trap),
    .cycles(cycles), .mc_dump(1'b0), .mc_d_in(di), .mc_d_in_v(div_), .mc_d_in_r(dir), .mc_d_out(dout),
    .mc_d_out_v(dov), .mc_d_out_r(dor), .mc_q_in(qi), .mc_q_in_v(qiv), .mc_q_in_r(qir), .mc_k_out(ko),
    .mc_k_out_v(kov), .mc_k_out_r(kor),
    // P-018: the Xcry TAP is held in reset on the V80 (the device JTAG belongs to the AMD shell; a later build can
    // reach the TAP through a BSCAN primitive); no fuses, no scan
    .tck(1'b0), .tms(1'b1), .tdi(1'b0), .trst_n(1'b0), .tdo(), .tdo_en(), .test_mode(1'b0), .scan_en(1'b0),
    .fuse_dis({NT{1'b0}}),
    .mc_clk(clk));   // P-019: on the V80 the clock crossing to the memory is in the AMD NoC (MC_ASYNC = 0)
  xcry_host_axil #(.NT(NT)) host (.clk(clk), .rst(rst), .s_awaddr(s_awaddr), .s_awvalid(s_awvalid),
    .s_awready(s_awready), .s_wdata(s_wdata), .s_wvalid(s_wvalid), .s_wready(s_wready), .s_bresp(s_bresp),
    .s_bvalid(s_bvalid), .s_bready(s_bready), .s_araddr(s_araddr), .s_arvalid(s_arvalid), .s_arready(s_arready),
    .s_rdata(s_rdata), .s_rresp(s_rresp), .s_rvalid(s_rvalid), .s_rready(s_rready), .h_valid(h_valid),
    .h_we(h_we), .h_sel(h_sel), .h_tile(h_tile), .h_addr(h_addr), .h_wdata(h_wdata), .h_ready(h_ready),
    .h_rvalid(h_rvalid), .h_rdata(h_rdata), .halted(halted), .busy(busy), .trap(trap), .cycles(cycles));
  genvar k;
  generate for (k = 0; k < 8; k = k + 1) begin : mc
    xcry_mc_axi #(.NT(NT), .BASE(DRAM_BASE)) b (.clk(clk), .rst(rst),
      .d_in(di[k*FD +: FD]), .d_in_v(div_[k]), .d_in_r(dir[k]), .d_out(dout[k*FD +: FD]), .d_out_v(dov[k]),
      .d_out_r(dor[k]), .q_in(qi[k*FR +: FR]), .q_in_v(qiv[k]), .q_in_r(qir[k]), .k_out(ko[k*FA +: FA]),
      .k_out_v(kov[k]), .k_out_r(kor[k]),
      .awaddr(m_awaddr[k*64 +: 64]), .awlen(m_awlen[k*8 +: 8]), .awsize(m_awsize[k*3 +: 3]), .awburst(m_awburst[k*2 +: 2]),
      .awvalid(m_awvalid[k]), .awready(m_awready[k]), .wdata(m_wdata[k*512 +: 512]), .wstrb(m_wstrb[k*64 +: 64]),
      .wlast(m_wlast[k]), .wvalid(m_wvalid[k]), .wready(m_wready[k]), .bresp(m_bresp[k*2 +: 2]), .bvalid(m_bvalid[k]),
      .bready(m_bready[k]), .araddr(m_araddr[k*64 +: 64]), .arlen(m_arlen[k*8 +: 8]), .arsize(m_arsize[k*3 +: 3]),
      .arburst(m_arburst[k*2 +: 2]), .arvalid(m_arvalid[k]), .arready(m_arready[k]), .rdata(m_rdata[k*512 +: 512]),
      .rresp(m_rresp[k*2 +: 2]), .rlast(m_rlast[k]), .rvalid(m_rvalid[k]), .rready(m_rready[k]));
  end endgenerate
endmodule
