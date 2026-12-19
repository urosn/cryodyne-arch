// Testbench for P-018 (DFT) on the chip top: JTAG TAP (IDCODE, BYPASS), tile disable by JTAG and by fuses
// (held in reset, mesh ports sink), MBIST of every stopped tile through JTAG, status and first failing line.
// Small chip: the 6 x 4 mesh with tiles 0, 1, 6, 7 present, no MX / VPU / STU, DEPTH = 4 lines per bank
// (128 lines per tile, 2 x 10 March C- operations per line).
//   iverilog -g2012 -o tb_dft.vvp tb_dft.v <chip sources>                                  -> clean SRAM
//   ... -DXCRY_SRAM_FAULT -DXCRY_SRAM_FAULT_BANK=5 -DXCRY_SRAM_FAULT_LINE=2 -DXCRY_SRAM_FAULT_BIT=300 -> one bad cell
// Prints PASS / FAIL lines and "DFT RESULT n errors".
module tb_dft;
  localparam NT = 24, DEPTH = 4, NB = 32;
  localparam [63:0] PRES = 64'hC3;               // tiles 0, 1, 6, 7
  reg clk = 0, rst = 1;
  always #5 clk = ~clk;
  reg tck = 0, tms = 1, tdi = 0, trst_n = 0;
  wire tdo, tdo_en;
  reg [NT-1:0] fuse = 0;
  reg h_valid = 0, h_we = 0; reg [1:0] h_sel = 0; reg [4:0] h_tile = 0; reg [31:0] h_addr = 0; reg [511:0] h_wdata = 0;
  wire h_ready, h_rvalid; wire [511:0] h_rdata; wire [NT-1:0] halted, busy, trap; wire [63:0] cycles;
  xcry_chip #(.FULL(64'h0), .PRESENT(PRES), .MXM(64'h0), .MCSIZE(4096), .DEPTH(DEPTH)) chip (.clk(clk), .rst(rst),
    .h_valid(h_valid), .h_we(h_we), .h_sel(h_sel), .h_tile(h_tile), .h_addr(h_addr), .h_wdata(h_wdata),
    .h_ready(h_ready), .h_rvalid(h_rvalid), .h_rdata(h_rdata), .halted(halted), .busy(busy), .trap(trap),
    .cycles(cycles), .mc_dump(1'b0), .mc_d_in(), .mc_d_in_v(), .mc_d_in_r(8'd0), .mc_d_out(0), .mc_d_out_v(8'd0),
    .mc_d_out_r(), .mc_q_in(), .mc_q_in_v(), .mc_q_in_r(8'd0), .mc_k_out(0), .mc_k_out_v(8'd0), .mc_k_out_r(),
    .tck(tck), .tms(tms), .tdi(tdi), .trst_n(trst_n), .tdo(tdo), .tdo_en(tdo_en), .test_mode(1'b0),
    .scan_en(1'b0), .fuse_dis(fuse), .mc_clk(clk));
  integer errors = 0;
  task check(input cond, input [8*64-1:0] what);
    begin
      if (cond) $display("PASS %0s", what); else begin $display("FAIL %0s", what); errors = errors + 1; end
    end
  endtask
  // ---- JTAG: TCK period 46 ns (unrelated to the 10 ns clk); TDO is sampled just before the rising edge
  reg tdo_s;
  task tclk(input m, input d);
    begin tms = m; tdi = d; #23 tdo_s = tdo; tck = 1; #23 tck = 0; end
  endtask
  task ir(input [3:0] code);
    integer i;
    begin
      tclk(1, 0); tclk(1, 0); tclk(0, 0); tclk(0, 0);           // RTI -> Select-DR -> Select-IR -> Capture -> Shift
      for (i = 0; i < 4; i = i + 1) tclk(i == 3, code[i]);      // last bit leaves Shift-IR
      tclk(1, 0); tclk(0, 0);                                    // Update-IR -> RTI
    end
  endtask
  reg [63:0] dout;
  task dr(input integer n, input [63:0] din);
    integer i;
    begin
      dout = 0;
      tclk(1, 0); tclk(0, 0); tclk(0, 0);                       // Select-DR -> Capture-DR -> Shift-DR
      for (i = 0; i < n; i = i + 1) begin tclk(i == n - 1, din[i]); dout[i] = tdo_s; end
      tclk(1, 0); tclk(0, 0);                                    // Update-DR -> RTI
    end
  endtask
  task host(input [1:0] sel, input [31:0] a, input [511:0] d);
    begin
      @(negedge clk); h_valid = 1; h_we = 1; h_sel = sel; h_addr = a; h_wdata = d;
      @(negedge clk); h_valid = 0; h_we = 0;
    end
  endtask
  task mbist_run(input [4:0] sel);
    begin
      ir(4'b1000); dr(6, {sel, 1'b0}); dr(6, {sel, 1'b1});      // rising edge of mbist_go
      repeat (12000) @(posedge clk);
    end
  endtask
`ifdef XCRY_SRAM_FAULT
  localparam FAULT = 1;
  localparam [31:0] FLINE = `XCRY_SRAM_FAULT_LINE * NB + `XCRY_SRAM_FAULT_BANK;
`else
  localparam FAULT = 0;
  localparam [31:0] FLINE = 0;
`endif
  initial begin
    repeat (4) @(posedge clk); rst = 0;
    #100 trst_n = 1;
    repeat (5) tclk(1, 0); tclk(0, 0);                          // Test-Logic-Reset -> RTI
    // 1. IDCODE is the instruction after reset
    dr(32, 0);
    check(dout[31:0] == 32'h0014_E001, "IDCODE after reset");
    // 2. BYPASS: one-bit delay
    ir(4'b1111); dr(8, 8'hA5);
    check(dout[7:0] == 8'h4A, "BYPASS delays TDI by one bit");
    // 3. tile disable: JTAG mask (tile 1) and fuse mask (tile 6)
    ir(4'b1001); dr(NT, 24'h000002); fuse = 24'h000040;
    repeat (20) @(posedge clk);
    host(2, 0, {488'd0, 24'hFFFFFF});                             // every run bit set
    repeat (5) @(posedge clk);
    check(chip.run_e[1] == 0 && chip.run_e[6] == 0 && chip.run_e[0] && chip.run_e[7], "disabled tiles held in reset");
    check(halted[1] && halted[6] && !busy[1] && !busy[6], "disabled tiles report halted, not busy");
    check(chip.dtor[1] && chip.qtor[1] && chip.ktor[1] && !chip.dtiv[1], "disabled tile sinks flits and sends none");
    ir(4'b1001); dr(NT, 0);
    check(dout[NT-1:0] == 24'h000002, "TILE_DIS reads back");
    fuse = 0;
    // 4. MBIST with tile 0 running: tiles 1, 6, 7 run it, tile 0 refuses
    host(2, 0, {488'd0, 24'h000001});
    repeat (20) @(posedge clk);
    mbist_run(5'd1);
    ir(4'b1010); dr(2 * NT, 0);
    check(dout[NT-1:0] == 24'hC2, "MBIST done on the stopped tiles only (1, 6, 7)");
    check(dout[2*NT-1:NT] == (FAULT ? 24'hC2 : 24'h0), FAULT ? "MBIST fail on every tested tile (fault in every SRAM)" : "MBIST pass on clean SRAM");
    ir(4'b1011); dr(36, 0);
    check(dout[31:0] == FLINE, FAULT ? "first failing line = faulty cell" : "no failing line");
    check(dout[35:32] == (FAULT ? 4'd1 : 4'd0), FAULT ? "found in E1 (r0 after w0), solid background" : "no failing element");
    $display("  MBIST_ADDR tile 1 = line %0d element %0d", dout[31:0], dout[35:32]);
    // 5. second run with every tile stopped
    host(2, 0, 512'd0);
    repeat (20) @(posedge clk);
    mbist_run(5'd7);
    ir(4'b1010); dr(2 * NT, 0);
    check(dout[NT-1:0] == 24'hC3, "second MBIST run: all four tiles done");
    $display("DFT RESULT %0d errors", errors);
    $finish;
  end
  initial begin #20000000; $display("FAIL timeout"); $display("DFT RESULT 1 errors"); $finish; end
endmodule
