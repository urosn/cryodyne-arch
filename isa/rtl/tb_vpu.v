// Testbench for xcry_vpu (task 20g): tile SRAM with two VPU ports + one testbench port, memory image mem.hex,
// instructions ins.hex as xcrysim executed them (3 x 128-bit words each: {f3, f7[6:0], rd, rs1, rs2},
// {xs1, xs2, fs1}, td). Prints one "R" line per instruction (x / f result, cycles), dumps v0..v31 and out.hex.
`timescale 1ns/1ps
module tb_vpu;
  parameter NINS = 64, LINES = 2048, DEPTH = 64;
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
  reg op_valid, op_f3; reg [6:0] op_f7; reg [4:0] op_rd, op_rs1, op_rs2; reg [31:0] xs1, xs2, fs1; reg [127:0] td;
  wire done, wx, wf, trap_v; wire [31:0] res; wire [7:0] trap_code; wire [6:0] vl; wire [63:0] bc;
  xcry_vpu u (.clk(clk), .rst(rst), .op_valid(op_valid), .op_f3(op_f3), .op_f7(op_f7), .op_rd(op_rd),
    .op_rs1(op_rs1), .op_rs2(op_rs2), .xs1(xs1), .xs2(xs2), .fs1(fs1), .td(td), .done(done), .wx(wx), .wf(wf),
    .res(res), .trap_v(trap_v), .trap_code(trap_code), .m_req(m_req), .m_we(m_we), .m_addr(m_addr),
    .m_wdata(m_wdata), .m_wbe(m_wbe), .m_gnt(gnt[1:0]), .m_rvalid(rvalid[1:0]), .m_rdata(rdata[1023:0]),
    .vl(vl), .busy_cycles(bc));
  reg [LW-1:0] IMG [0:LINES-1];
  reg [127:0] INS [0:NINS*3-1];
  integer nins, i, f, cyc, t0, nlines, tr;
  always @(posedge clk) cyc = cyc + 1;
  initial begin
    cyc = 0; op_valid = 0; tb_req = 0; tb_we = 0;
    if (!$value$plusargs("NINS=%d", nins)) nins = 0;
    if (!$value$plusargs("LINES=%d", nlines)) nlines = LINES;
    $readmemh("mem.hex", IMG);
    $readmemh("ins.hex", INS);
    repeat (3) @(negedge clk); rst = 0;
    for (i = 0; i < nlines; i = i + 1) begin
      tb_req = 1; tb_we = 1; tb_addr = i; tb_wdata = IMG[i];
      @(posedge clk); #0.1; while (!gnt[2]) begin @(posedge clk); #0.1; end
      @(negedge clk);
    end
    tb_req = 0; tb_we = 0;
    for (i = 0; i < nins; i = i + 1) begin
      @(negedge clk);
      {op_f3, op_f7, op_rd, op_rs1, op_rs2} = INS[i*3][22:0];
      {xs1, xs2, fs1} = INS[i*3+1][95:0]; td = INS[i*3+2];
      op_valid = 1; t0 = cyc; tr = 0;
      @(negedge clk); op_valid = 0;
      while (!done) begin @(posedge clk); #0.1; if (trap_v) tr = trap_code; end
      if (trap_v) tr = trap_code;
      $display("R %0d %0d %0d %08x %0d %0d", i, wx, wf, res, cyc - t0, tr);
    end
    @(negedge clk); @(negedge clk);
    f = $fopen("vreg.hex", "w");
    for (i = 0; i < 32; i = i + 1) $fdisplay(f, "%h", u.V[i]);
    $fclose(f);
    f = $fopen("out.hex", "w");
    for (i = 0; i < nlines; i = i + 1) begin
      tb_req = 1; tb_we = 0; tb_addr = i;
      @(posedge clk); #0.1; while (!gnt[2]) begin @(posedge clk); #0.1; end
      @(posedge clk); #0.1; $fdisplay(f, "%h", rdata[2*LW +: LW]);
      @(negedge clk); tb_req = 0; @(negedge clk);
    end
    $fclose(f);
    $display("END %0d", cyc);
    $finish;
  end
endmodule
