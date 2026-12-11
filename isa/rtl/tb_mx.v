// Testbench: LDW + SWAP + MM (or MMZ) + ST for xcry_mx, inputs and outputs as hex files.
`timescale 1ns/1ps
module tb;
  parameter N = 64;
  parameter BF16 = 1;
  parameter FP4X2 = 0;
  localparam SB = (N < 16 ? 1 : N/16) * 8, GB = (FP4X2 == 2 ? N : N < 32 ? 1 : N/32) * 8;
  reg clk = 0, rst = 1;
  always #1 clk = ~clk;
  reg mode, mode4;
  reg [SB-1:0] w_scl, a_scl; reg [GB-1:0] w_gmax;
  reg [SB-1:0] WS [0:N-1]; reg [SB-1:0] AS [0:255]; reg [GB-1:0] GM [0:0];
  reg w_valid = 0, w_first = 0, w_swap = 0, a_valid = 0, a_acc = 0, a_z = 1, st_valid = 0, st_acc = 0;
  reg [N*16-1:0] w_row, a_row;
  reg [7:0] a_idx, a_off, st_row;
  wire a_ready, st_ov;
  wire [N*32-1:0] st_data;
  xcry_mx #(.N(N), .BF16(BF16), .FP4X2(FP4X2)) u (.clk(clk), .rst(rst), .mode_bf16(mode), .mode_fp4(mode4),
    .w_scl(w_scl), .w_gmax(w_gmax), .a_scl(a_scl), .w_valid(w_valid), .w_first(w_first),
    .w_row(w_row), .w_swap(w_swap), .w_krow(7'd0), .w_fp4(1'b0), .r_valid(1'b0), .r_acc(1'b0), .r_row(8'd0),
    .r_alpha(32'd0), .r_zero(1'b0), .a_valid(a_valid), .a_row(a_row), .a_rowidx(a_idx), .a_acc(a_acc),
    .a_off(a_off), .a_z(a_z), .a_ready(a_ready), .st_valid(st_valid), .st_acc(st_acc), .st_row(st_row),
    .st_data(st_data), .st_out_valid(st_ov));
  reg [15:0] W [0:N*N-1];
  reg [15:0] A [0:256*N-1];
  integer M, i, j, f, t0, tlast, cyc, off, acc, mmz;
  always @(posedge clk) begin
    cyc = cyc + 1;
    if (u.tcol[N-1][29]) tlast = cyc;
  end
  initial begin
    cyc = 0; tlast = 0;
    if (!$value$plusargs("M=%d", M)) M = 64;
    if (!$value$plusargs("MODE=%d", i)) i = 0;
    mode = (i == 1); mode4 = (i == 2);    // MODE: 0 FP8, 1 BF16, 2 MXFP4 x2
    w_scl = 0; a_scl = 0; w_gmax = 0;
    if (mode4) begin $readmemh("ws.hex", WS); $readmemh("as.hex", AS); $readmemh("gm.hex", GM); w_gmax = GM[0]; end
    if (!$value$plusargs("OFF=%d", off)) off = 0;
    if (!$value$plusargs("ACC=%d", acc)) acc = 0;
    if (!$value$plusargs("Z=%d", mmz)) mmz = 1;
    $readmemh("w.hex", W);
    $readmemh("a.hex", A);
    @(posedge clk); @(posedge clk); rst = 0;
    // MX.LDW: last row first
    for (i = 0; i < N; i = i + 1) begin
      @(negedge clk);
      w_valid = 1; w_first = (i == 0);
      for (j = 0; j < N; j = j + 1) w_row[j*16 +: 16] = W[(N-1-i)*N + j];
      if (mode4) w_scl = WS[N-1-i];
    end
    @(negedge clk); w_valid = 0; w_swap = 1;
    @(negedge clk); w_swap = 0;
    // MX.MM(Z)
    t0 = -1;
    i = 0;
    while (i < M) begin
      @(negedge clk);
      if (a_ready) begin
        a_valid = 1; a_idx = i; a_off = off; a_acc = acc; a_z = mmz;
        for (j = 0; j < N; j = j + 1) a_row[j*16 +: 16] = A[i*N + j];
        if (mode4) a_scl = AS[i];
        if (t0 < 0) t0 = cyc;
        i = i + 1;
      end else a_valid = 0;
    end
    @(negedge clk); a_valid = 0;
    repeat (2 * N + 8) @(negedge clk);
    $display("LAT %0d", tlast - t0);
    // MX.ST
    f = $fopen("out.hex", "w");
    for (i = 0; i < M; i = i + 1) begin
      @(negedge clk); st_valid = 1; st_acc = acc; st_row = off + i;
      @(negedge clk); st_valid = 0;
      for (j = 0; j < N; j = j + 1) $fwrite(f, "%08x\n", st_data[j*32 +: 32]);
    end
    $fclose(f);
    $finish;
  end
endmodule
