// Testbench for xcry_drain (task 20a): one accumulator row per cycle, configuration from plusargs, data from hex.
`timescale 1ns/1ps
module tb_drain;
  parameter N = 64;
  reg clk = 0;
  always #1 clk = ~clk;
  reg in_valid = 0; reg [N*32-1:0] in_row, bias, colscale; reg [7:0] in_r; reg [31:0] scale;
  reg bias_en, cs_en, resid; reg [1:0] mask, rowop, act, odt; reg [127:0] stat_in;
  wire out_valid; wire [N*32-1:0] out_row; wire [127:0] stat_out;
  xcry_drain #(.N(N)) u (.clk(clk), .in_valid(in_valid), .in_row(in_row), .in_r(in_r), .scale(scale),
    .bias_en(bias_en), .bias(bias), .cs_en(cs_en), .colscale(colscale), .mask(mask), .rowop(rowop), .act(act),
    .resid(resid), .odt(odt), .stat_in(stat_in), .out_valid(out_valid), .out_row(out_row), .stat_out(stat_out), .out_r());
  reg [31:0] Y [0:256*N-1]; reg [31:0] B [0:N-1]; reg [31:0] C [0:N-1]; reg [31:0] S [0:4*256-1];
  integer M, i, j, f, g, t;
  initial begin
    if (!$value$plusargs("M=%d", M)) M = 4;
    if (!$value$plusargs("SCALE=%h", scale)) scale = 32'h3F800000;
    if (!$value$plusargs("BIAS=%d", t)) t = 0; bias_en = t;
    if (!$value$plusargs("CS=%d", t)) t = 0; cs_en = t;
    if (!$value$plusargs("MASK=%d", t)) t = 0; mask = t;
    if (!$value$plusargs("ROWOP=%d", t)) t = 0; rowop = t;
    if (!$value$plusargs("ACT=%d", t)) t = 0; act = t;
    if (!$value$plusargs("RESID=%d", t)) t = 0; resid = t;
    if (!$value$plusargs("ODT=%d", t)) t = 0; odt = t;
    $readmemh("y.hex", Y); $readmemh("b.hex", B); $readmemh("c.hex", C); $readmemh("s.hex", S);
    for (j = 0; j < N; j = j + 1) begin bias[j*32 +: 32] = B[j]; colscale[j*32 +: 32] = C[j]; end
    f = $fopen("out.hex", "w"); g = $fopen("stat.hex", "w");
    for (i = 0; i < M; i = i + 1) begin
      @(negedge clk);
      in_valid = 1; in_r = i;
      for (j = 0; j < N; j = j + 1) in_row[j*32 +: 32] = Y[i*N + j];
      stat_in = {S[4*i+3], S[4*i+2], S[4*i+1], S[4*i]};
      @(negedge clk); in_valid = 0;
      while (!out_valid) @(negedge clk);
      for (j = 0; j < N; j = j + 1) $fwrite(f, "%08x\n", out_row[j*32 +: 32]);
      $fwrite(g, "%08x\n%08x\n%08x\n%08x\n", stat_out[31:0], stat_out[63:32], stat_out[95:64], stat_out[127:96]);
    end
    $fclose(f); $fclose(g);
    $finish;
  end
endmodule
