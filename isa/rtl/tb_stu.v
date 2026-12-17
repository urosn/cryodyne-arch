// Testbench for xcry_stu (task 20h): tile SRAM with two STU ports + one testbench port, memory image mem.hex,
// orders ord.hex (7 x 128-bit words each: {op, var, w, s}, then td S, K, V, Q, O, g; task 85: op = ord_op (0 STU.GDN,
// 1..7 synchronous ops with their descriptor in the first td word), var = 1 for STU.GDN.V). Prints CYCLES, dumps out.hex.
`timescale 1ns/1ps
module tb_stu;
  parameter NORD = 4, LINES = 4096, DEPTH = 128;
  localparam LW = 512;
  reg clk = 0, rst = 1;
  always #1 clk = ~clk;
  reg [2:0] req, we; reg [95:0] addr; reg [3*LW-1:0] wdata; reg [191:0] wbe;
  wire [2:0] gnt, rvalid; wire [3*LW-1:0] rdata; wire [63:0] hpm7;
  wire [1:0] m_req, m_we; wire [63:0] m_addr; wire [1023:0] m_wdata; wire [127:0] m_wbe;
  reg tb_req, tb_we; reg [31:0] tb_addr; reg [LW-1:0] tb_wdata;
  always @* begin
    req = {tb_req, m_req}; we = {tb_we, m_we}; addr = {tb_addr, m_addr}; wdata = {tb_wdata, m_wdata};
    wbe = {{64{1'b1}}, m_wbe};
  end
  xcry_sram #(.P(3), .NB(32), .DEPTH(DEPTH)) sram (.clk(clk), .rst(rst), .req(req), .we(we), .addr(addr),
    .wdata(wdata), .wbe(wbe), .gnt(gnt), .rvalid(rvalid), .rdata(rdata), .hpm7(hpm7));
  reg ov, ovar; reg [2:0] oop; reg [6*128-1:0] otd; reg [3:0] ow; reg [4:0] os;
  wire ordy, want, dv, tv, busy; wire [3:0] wsem; wire [4:0] ds; wire [7:0] tc; wire [63:0] bc;
  xcry_stu u (.clk(clk), .rst(rst), .ord_valid(ov), .ord_ready(ordy), .ord_td(otd), .ord_w(ow), .ord_s(os), .ord_op(oop), .ord_f(32'd0), .ord_var(ovar),
    .sw_want(want), .sw_sem(wsem), .sw_grant(1'b1), .done_v(dv), .done_s(ds), .trap_v(tv), .trap_code(tc),
    .m_req(m_req), .m_we(m_we), .m_addr(m_addr), .m_wdata(m_wdata), .m_wbe(m_wbe), .m_gnt(gnt[1:0]),
    .m_rvalid(rvalid[1:0]), .m_rdata(rdata[1023:0]), .busy(busy), .busy_cycles(bc));
  always @(posedge clk) if (tv) $display("TRAP %02x", tc);
  reg [LW-1:0] IMG [0:LINES-1];
  reg [127:0] ORD [0:NORD*7-1];
  integer nord, i, k, f, cyc, t0, nlines;
  always @(posedge clk) cyc = cyc + 1;
  initial begin
    cyc = 0; ov = 0; tb_req = 0; tb_we = 0;
    if (!$value$plusargs("NORD=%d", nord)) nord = 0;
    if (!$value$plusargs("LINES=%d", nlines)) nlines = LINES;
    $readmemh("mem.hex", IMG);
    $readmemh("ord.hex", ORD);
    repeat (3) @(negedge clk); rst = 0;
    for (i = 0; i < nlines; i = i + 1) begin
      tb_req = 1; tb_we = 1; tb_addr = i; tb_wdata = IMG[i];
      @(posedge clk); #0.1; while (!gnt[2]) begin @(posedge clk); #0.1; end
      @(negedge clk);
    end
    tb_req = 0; tb_we = 0;
    @(negedge clk); t0 = cyc;
    for (i = 0; i < nord; i = i + 1) begin
      {oop, ovar, ow, os} = ORD[i*7][12:0];
      for (k = 0; k < 6; k = k + 1) otd[k*128 +: 128] = ORD[i*7 + 1 + k];
      ov = 1; #0.2; while (!ordy) begin @(negedge clk); #0.2; end
      @(negedge clk);
    end
    ov = 0;
    @(negedge clk); while (busy) @(negedge clk);
    $display("CYCLES %0d", cyc - t0);
    f = $fopen("out.hex", "w");
    for (i = 0; i < nlines; i = i + 1) begin
      tb_req = 1; tb_we = 0; tb_addr = i;
      @(posedge clk); #0.1; while (!gnt[2]) begin @(posedge clk); #0.1; end
      @(posedge clk); #0.1; $fdisplay(f, "%h", rdata[2*LW +: LW]);
      @(negedge clk); tb_req = 0; @(negedge clk);
    end
    $fclose(f);
    $finish;
  end
endmodule
