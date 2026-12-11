// Testbench for xcry_mxu (task 20b): tile SRAM (xcry_sram, ports A, W, D of the MX unit + one testbench port),
// orders from ord.hex as xcrysim captured them at issue, semaphores w / s, memory image in mem.hex / out.hex.
// ord.hex, one order per line (hex fields): op acc w s x f td tdb tdc tdd
`timescale 1ns/1ps
module tb_mxu;
  parameter N = 64, DEPTH = 128, NORD = 64, LINES = 4096;
  localparam LW = 512;
  reg clk = 0, rst = 1;
  always #1 clk = ~clk;
  // ---------------- SRAM: ports 0..3 = MX unit, 4 = testbench
  reg [4:0] req, we; reg [159:0] addr; reg [5*LW-1:0] wdata; reg [319:0] wbe;
  wire [4:0] gnt, rvalid; wire [5*LW-1:0] rdata; wire [63:0] hpm7;
  wire [3:0] m_req, m_we; wire [127:0] m_addr; wire [2047:0] m_wdata; wire [255:0] m_wbe;
  reg tb_req, tb_we; reg [31:0] tb_addr; reg [LW-1:0] tb_wdata;
  always @* begin
    req = {tb_req, m_req}; we = {tb_we, m_we}; addr = {tb_addr, m_addr}; wdata = {tb_wdata, m_wdata};
    wbe = {{64{1'b1}}, m_wbe};
  end
  xcry_sram #(.P(5), .NB(32), .DEPTH(DEPTH)) sram (.clk(clk), .rst(rst), .req(req), .we(we), .addr(addr),
    .wdata(wdata), .wbe(wbe), .gnt(gnt), .rvalid(rvalid), .rdata(rdata), .hpm7(hpm7));
  // ---------------- MX unit
  reg ord_valid; wire ord_ready; reg [2:0] ord_op, ord_acc; reg [127:0] ord_td, ord_tdb, ord_tdc, ord_tdd;
  reg [31:0] ord_x, ord_f; reg [3:0] ord_w; reg [4:0] ord_s;
  wire [1:0] sw_want; wire [7:0] sw_sem; reg [1:0] sw_grant; wire [4:0] done_v; wire [24:0] done_s;
  wire trap_v; wire [7:0] trap_code; wire busy; wire [63:0] stc;
  xcry_mxu #(.N(N)) u (.clk(clk), .rst(rst), .ord_valid(ord_valid), .ord_ready(ord_ready), .ord_op(ord_op),
    .ord_acc(ord_acc), .ord_td(ord_td), .ord_x(ord_x), .ord_f(ord_f), .ord_tdb(ord_tdb), .ord_tdc(ord_tdc),
    .ord_tdd(ord_tdd), .ord_w(ord_w), .ord_s(ord_s), .sw_want(sw_want), .sw_sem(sw_sem), .sw_grant(sw_grant),
    .done_v(done_v), .done_s(done_s), .trap_v(trap_v), .trap_code(trap_code), .m_req(m_req), .m_we(m_we),
    .m_addr(m_addr), .m_wdata(m_wdata), .m_wbe(m_wbe), .m_gnt(gnt[3:0]), .m_rvalid(rvalid[3:0]),
    .m_rdata(rdata[2047:0]), .busy(busy), .st_busy_cycles(stc));
  // ---------------- semaphores: grant a head if sem[w] > 0 (w = 0: always), main queue first
  integer sem [0:31]; integer k, d;
  always @* begin
    sw_grant = 2'b00; d = 0;
    if (sw_want[0]) sw_grant[0] = sw_sem[3:0] == 0 || sem[sw_sem[3:0]] > 0;
    if (sw_want[1]) sw_grant[1] = sw_sem[7:4] == 0 ||
        sem[sw_sem[7:4]] > ((sw_grant[0] && sw_sem[3:0] == sw_sem[7:4]) ? 1 : 0);
  end
  always @(posedge clk) if (!rst) begin
    if (sw_grant[0] && sw_sem[3:0] != 0) sem[sw_sem[3:0]] = sem[sw_sem[3:0]] - 1;
    if (sw_grant[1] && sw_sem[7:4] != 0) sem[sw_sem[7:4]] = sem[sw_sem[7:4]] - 1;
    for (k = 0; k < 5; k = k + 1) if (done_v[k]) sem[done_s[k*5 +: 5]] = sem[done_s[k*5 +: 5]] + 1;
    if (trap_v) begin $display("TRAP %02x", trap_code); end
  end
  // ---------------- run
  reg [LW-1:0] IMG [0:LINES-1];
  reg [127:0] ORD [0:NORD*8-1];
  integer nord, i, f, cyc, t0, t1, nlines;
  always @(posedge clk) cyc = cyc + 1;
  initial begin
    cyc = 0; ord_valid = 0; tb_req = 0; tb_we = 0;
    for (k = 0; k < 32; k = k + 1) sem[k] = 0;
    if (!$value$plusargs("NORD=%d", nord)) nord = 0;
    if (!$value$plusargs("LINES=%d", nlines)) nlines = LINES;
    $readmemh("mem.hex", IMG);
    $readmemh("ord.hex", ORD);
    repeat (3) @(negedge clk); rst = 0;
    // load the image through the testbench port
    for (i = 0; i < nlines; i = i + 1) begin
      tb_req = 1; tb_we = 1; tb_addr = i; tb_wdata = IMG[i];
      @(posedge clk); #0.1; while (!gnt[4]) begin @(posedge clk); #0.1; end
      @(negedge clk);
    end
    tb_req = 0; tb_we = 0;
    @(negedge clk);
    t0 = cyc;
    // issue the orders (one per cycle while the queue has room, like the tile issue logic)
    for (i = 0; i < nord; i = i + 1) begin
      ord_valid = 1;
      {ord_op, ord_acc, ord_w, ord_s} = ORD[i*8][15:0];
      ord_x = ORD[i*8+1][31:0]; ord_f = ORD[i*8+2][31:0];
      ord_td = ORD[i*8+3]; ord_tdb = ORD[i*8+4]; ord_tdc = ORD[i*8+5]; ord_tdd = ORD[i*8+6];
      #0.2; while (!ord_ready) begin @(negedge clk); #0.2; end
      @(negedge clk);
    end
    ord_valid = 0;
    // FENCE.ACC
    @(negedge clk); while (busy) @(negedge clk);
    t1 = cyc;
    $display("CYCLES %0d", t1 - t0);
    $display("STBUSY %0d", stc);
    $display("HPM7 %0d", hpm7);
    // dump
    f = $fopen("out.hex", "w");
    for (i = 0; i < nlines; i = i + 1) begin
      tb_req = 1; tb_we = 0; tb_addr = i;
      @(posedge clk); #0.1; while (!gnt[4]) begin @(posedge clk); #0.1; end
      @(posedge clk); #0.1;
      $fwrite(f, "%0128x\n", rdata[4*LW +: LW]);
      @(negedge clk);
    end
    $fclose(f);
    $finish;
  end
endmodule
