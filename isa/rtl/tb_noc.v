// Testbench for xcry_noc (task 20f): every tile plays a list of transfers (destination mask, edge flag, flits);
// a flit stands for 192 bytes (payload = {transfer id, sequence number}). Tiles sink one flit per cycle; the
// north / south edge ports of columns 0, 2, 3, 5 are LPDDR5X controllers that sink 1213 / 8 bytes per cycle each
// (token bucket); other edge ports are not connected. Every delivery is logged for the Python checker.
// tx.hex per tile, NX entries of {id[15:0], edge, nflits[15:0], mask[23:0]} (zero nflits ends the list).
`timescale 1ns/1ps
module tb_noc;
  parameter COLS = 6, ROWS = 4, NX = 16, DEPTH = 2;
  localparam NT = COLS * ROWS, W = 32, F = W + NT + 1;
  reg clk = 0, rst = 1;
  always #1 clk = ~clk;
  reg [NT*F-1:0] t_in; reg [NT-1:0] t_in_v; wire [NT-1:0] t_in_r;
  wire [NT*F-1:0] t_out; wire [NT-1:0] t_out_v; reg [NT-1:0] t_out_r;
  wire [2*COLS*F-1:0] e_out; wire [2*COLS-1:0] e_out_v, e_in_r; reg [2*COLS-1:0] e_out_r;
  xcry_noc #(.W(W), .DEPTH(DEPTH), .COLS(COLS), .ROWS(ROWS)) noc (.clk(clk), .rst(rst), .t_in(t_in),
    .t_in_v(t_in_v), .t_in_r(t_in_r), .t_out(t_out), .t_out_v(t_out_v), .t_out_r(t_out_r),
    .e_in({2*COLS*F{1'b0}}), .e_in_v({2*COLS{1'b0}}), .e_in_r(e_in_r), .e_out(e_out), .e_out_v(e_out_v),
    .e_out_r(e_out_r));
  reg [63:0] TX [0:NT*NX-1];
  integer xi [0:NT-1]; integer sq [0:NT-1]; integer bucket [0:2*COLS-1];
  integer t, e, cyc, f, left, idle;
  reg [63:0] cur;
  function is_mc(input integer col); is_mc = col == 0 || col == 2 || col == 3 || col == 5; endfunction
  // sources: drive the head flit of the current transfer; advance on acceptance
  always @* begin
    for (t = 0; t < NT; t = t + 1) begin
      cur = TX[t*NX + xi[t]];
      t_in_v[t] = !rst && xi[t] < NX && cur[39:24] != 0;
      t_in[t*F +: F] = {cur[40], cur[23:0], cur[63:48], sq[t][15:0]};
    end
    for (e = 0; e < 2 * COLS; e = e + 1) e_out_r[e] = is_mc(e % COLS) && bucket[e] >= 1536;
    t_out_r = {NT{1'b1}};
  end
  always @(posedge clk) if (!rst) begin
    cyc = cyc + 1;
    for (t = 0; t < NT; t = t + 1) begin
      cur = TX[t*NX + xi[t]];
      if (t_in_v[t] && t_in_r[t]) begin
        if (sq[t] + 1 == cur[39:24]) begin xi[t] = xi[t] + 1; sq[t] = 0; end else sq[t] = sq[t] + 1;
      end
      if (t_out_v[t]) $fwrite(f, "T %0d %0d %0d %0d\n", t, t_out[t*F + 16 +: 16], t_out[t*F +: 16], cyc);
    end
    for (e = 0; e < 2 * COLS; e = e + 1) begin
      if (e_out_v[e] && e_out_r[e]) begin
        $fwrite(f, "E %0d %0d %0d %0d\n", e, e_out[e*F + 16 +: 16], e_out[e*F +: 16], cyc);
        bucket[e] = bucket[e] - 1536;
      end
      if (bucket[e] < 4 * 1536) bucket[e] = bucket[e] + 1213;
    end
  end
  initial begin
    $readmemh("tx.hex", TX);
    f = $fopen("rx.txt", "w");
    cyc = 0;
    for (t = 0; t < NT; t = t + 1) begin xi[t] = 0; sq[t] = 0; end
    for (e = 0; e < 2 * COLS; e = e + 1) bucket[e] = 0;
    repeat (3) @(negedge clk); rst = 0;
    idle = 0;
    while (idle < 40) begin
      @(negedge clk);
      left = 0;
      for (t = 0; t < NT; t = t + 1) if (t_in_v[t] || t_out_v[t]) left = 1;
      for (e = 0; e < 2 * COLS; e = e + 1) if (e_out_v[e]) left = 1;
      idle = left ? 0 : idle + 1;
      if (cyc > 200000) idle = 100;
    end
    $display("CYCLES %0d", cyc - 40);
    $fclose(f);
    $finish;
  end
endmodule
