// Testbench: LDW + SWAP + MM (or MMZ) + ST for xcry_mx, inputs and outputs as hex files.
`timescale 1ns/1ps
module tb;
  parameter N = 64;
  parameter BF16 = 1;
  reg clk = 0, rst = 1;
  always #1 clk = ~clk;
  reg mode;
  reg w_valid = 0, w_first = 0, w_swap = 0, a_valid = 0, a_acc = 0, a_z = 1, st_valid = 0, st_acc = 0;
  reg [N*16-1:0] w_row, a_row;
  reg [7:0] a_idx, a_off, st_row;
  wire a_ready, st_ov;
  wire [N*32-1:0] st_data;
  xcry_mx #(.N(N), .BF16(BF16)) u (.clk(clk), .rst(rst), .mode_bf16(mode), .w_valid(w_valid), .w_first(w_first),
    .w_row(w_row), .w_swap(w_swap), .a_valid(a_valid), .a_row(a_row), .a_rowidx(a_idx), .a_acc(a_acc),
    .a_off(a_off), .a_z(a_z), .a_ready(a_ready), .st_valid(st_valid), .st_acc(st_acc), .st_row(st_row),
    .st_data(st_data), .st_out_valid(st_ov));
  reg [15:0] W [0:N*N-1];
  reg [15:0] A [0:256*N-1];
  integer M, i, j, f, t0, tlast, cyc, off, acc, mmz;
  always @(posedge clk) begin
    cyc = cyc + 1;
    if (u.tcol[N-1][27]) tlast = cyc;
  end
  initial begin
    cyc = 0; tlast = 0;
    if (!$value$plusargs("M=%d", M)) M = 64;
    if (!$value$plusargs("MODE=%d", mode)) mode = 0;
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
