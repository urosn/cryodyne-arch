// Testbench for xcry_chip (tasks 20i / 20j / 20k): loads programs and memory through the host bus, runs the
// tiles, waits until every running tile has halted and its units are idle, dumps memory.
// Inputs: prog.hex {tile[7:0], word index[23:0], word[31:0]} (+NPROG), init.hex {tile, line, data[511:0]}
// (+NINIT), dump.hex {tile, line} (+NDUMP), mcK.hex, +RUN=<hex mask of tiles to run>.
// Outputs: CYCLES, out.hex, mcK_out.hex, TRAP lines.
`timescale 1ns/1ps
module tb_chip;
  parameter [63:0] FULL = 64'h1; parameter NMX = 1, NMAX = 16384, MCSIZE = 65536, DEPTH = 1280, REV = 0;
  // P-019: MCA = 1 puts the LPDDR5X controller stubs on their own clock (half period MCH ns, clk: 1 ns)
  parameter MCA = 0; parameter real MCH = 1.37;
  reg clk = 0, rst = 1, dump = 0;
  always #1 clk = ~clk;
  reg mclk = 0; always #(MCH) mclk = ~mclk;
  reg h_valid = 0, h_we = 0; reg [1:0] h_sel = 0; reg [4:0] h_tile = 0; reg [31:0] h_addr = 0; reg [511:0] h_wdata = 0;
  wire h_ready, h_rvalid; wire [511:0] h_rdata; wire [23:0] halted, busy, trap; wire [63:0] cycles;
  xcry_chip #(.FULL(FULL), .NMX(NMX), .MCSIZE(MCSIZE), .DEPTH(DEPTH), .REV(REV), .MC_ASYNC(MCA)) chip (.clk(clk), .rst(rst), .h_valid(h_valid),
    .h_we(h_we), .h_sel(h_sel), .h_tile(h_tile), .h_addr(h_addr), .h_wdata(h_wdata), .h_ready(h_ready),
    .h_rvalid(h_rvalid), .h_rdata(h_rdata), .halted(halted), .busy(busy), .trap(trap), .cycles(cycles), .mc_dump(dump),
    .mc_d_in_r(8'd0), .mc_d_out(0), .mc_d_out_v(8'd0), .mc_q_in_r(8'd0), .mc_k_out(0), .mc_k_out_v(8'd0),
    .tck(1'b0), .tms(1'b1), .tdi(1'b0), .trst_n(1'b0), .tdo(), .tdo_en(), .test_mode(1'b0), .scan_en(1'b0), .fuse_dis(0),  // P-018: TAP held in reset
    .mc_clk(MCA ? mclk : clk));
  reg [63:0] PROG [0:NMAX-1]; reg [543:0] INIT [0:NMAX-1]; reg [31:0] DUMP [0:NMAX-1];
  integer nprog, ninit, ndump, i, f, t0, maxc; reg [23:0] runm;
  task hw(input [1:0] sel, input [4:0] tl, input [31:0] a, input [511:0] d);
    begin
      @(negedge clk); h_valid = 1; h_we = 1; h_sel = sel; h_tile = tl; h_addr = a; h_wdata = d;
      #0.2; while (!h_ready) begin @(negedge clk); #0.2; end
      @(negedge clk); h_valid = 0;
    end
  endtask
  initial begin
    if (!$value$plusargs("NPROG=%d", nprog)) nprog = 0;
    if (!$value$plusargs("NINIT=%d", ninit)) ninit = 0;
    if (!$value$plusargs("NDUMP=%d", ndump)) ndump = 0;
    if (!$value$plusargs("RUN=%h", runm)) runm = 1;
    if (!$value$plusargs("MAXC=%d", maxc)) maxc = 200000;
    $readmemh("prog.hex", PROG); $readmemh("init.hex", INIT); $readmemh("dump.hex", DUMP);
    repeat (MCA ? 20 : 3) @(negedge clk); rst = 0;   // P-019: >= 3 mc_clk cycles
    for (i = 0; i < nprog; i = i + 1) hw(0, PROG[i][63:56], PROG[i][55:32], {480'd0, PROG[i][31:0]});
    for (i = 0; i < ninit; i = i + 1) hw(1, INIT[i][543:536], INIT[i][535:512], INIT[i][511:0]);
    hw(2, 0, 0, {488'd0, runm});
    t0 = cycles;
    @(negedge clk); @(negedge clk);
    while (((halted & runm) != runm || (busy & runm) != 0) && cycles - t0 < maxc && (trap & runm) == 0) @(negedge clk);
    $display("CYCLES %0d", cycles - t0);
    if (trap & runm) $display("TRAPPED %h", trap);
    if ((halted & runm) != runm) $display("NOT HALTED %h busy %h", halted, busy);
    hw(2, 0, 0, 0);
    f = $fopen("out.hex", "w");
    for (i = 0; i < ndump; i = i + 1) begin
      @(negedge clk); h_valid = 1; h_we = 0; h_sel = 1; h_tile = DUMP[i][31:24]; h_addr = DUMP[i][23:0];
      #0.2; while (!h_ready) begin @(negedge clk); #0.2; end
      @(negedge clk); h_valid = 0;
      while (!h_rvalid) @(negedge clk);
      $fwrite(f, "%0128x\n", h_rdata);
    end
    $fclose(f);
    dump = 1; #1;
    $finish;
  end
endmodule
