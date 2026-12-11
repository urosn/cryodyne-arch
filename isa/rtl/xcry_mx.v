// 0.3.7 (task 20b): SKEW = 1 is the array as the MX control unit (xcry_mxu.v) drives it. SWAP becomes a token in the
// activation stream (w_swap = inject it): PE (k, j) takes the shadow weights when the token passes, k + j cycles
// later, so rows of the previous MX.MM still in the array keep the old weights and the next MX.MM may follow the
// SWAP at once (xcrysim: MX.MM holds the array input for M cycles only). LDW writes cell row w_krow of every
// column; column j sees the write j cycles later, behind the token, so the next LDW may follow the SWAP at once
// (xcrysim: MX.LDW runs beside MX.MM). Costs: a delay line of j x 23 bits per column (~46 k flops per array) and
// a 2-entry FIFO per column for the weight maximum exponent. Requires BF16 = 0 (D-010).
// r_valid: one accumulator row per cycle, MX.RSCALE (row *= r_alpha, FP32 RNE) or MX.ZERO (r_zero).
// 0.3.6 (task 20c): FP4X2=1 adds MXFP4 x MXFP4 at twice the FP8 rate (mode_fp4): a weight block of 2N x N
// (cell row r holds rows 2r, 2r+1; lane j of w_row = {code(2r+1, j), code(2r, j)}), activation rows of 2N codes.
// Block scales (E8M0, 32 elements): w_scl = the 2 x N/32 scales of the two weight rows of this cell row
// ({row 2r+1 groups, row 2r groups}), w_gmax = per column group the maximum weight scale of the whole block (the
// LDW front end reads the scale table first, 2N x N / 32 bytes), a_scl = the 2N / 32 scales of the activation row.
// The edge turns them into exponents below the maximum (flush past 15) and the tags carry the maxima to int -> FP32.
// FP4X2=2 (proposal, weight scale blocks along K): lane j of w_row = {scale of column j for the K block of this
// cell row, codes}, w_gmax = per column the maximum of its 2N / 32 scales; w_scl is unused.
// Xcry 0.3.2 RTL: one MX unit = N x N weight-stationary array (xcry_pe), input skew, BF16 edge
// converter (two passes, rows interleaved hi / lo), column-maximum logic for weights, row tags along
// the bottom edge, int -> FP32 conversion, two accumulators of 256 x N FP32 addressed in 64-row tiles
// (acc0..acc7 = accumulator n & 1, first row 64 (n >> 1)), MMZ, and the drain port (MX.ST, FP32 rows).
// Timing: the result of activation row m, column j is written at cycle m + N + j + 1 after row m enters,
// so an M-row MX.MM ends M + 2N - 1 cycles after it starts (xcrysim: "M + 127" for N = 64).
module xcry_mx #(parameter N = 64, parameter BF16 = 1, parameter PSUM = 46, parameter FP4X2 = 0, parameter SKEW = 0) (
  input clk, input rst, input mode_bf16, input mode_fp4,
  input [(N < 16 ? 1 : N/16)*8-1:0] w_scl, input [(FP4X2 == 2 ? N : N < 32 ? 1 : N/32)*8-1:0] w_gmax,
  input [(N < 16 ? 1 : N/16)*8-1:0] a_scl,
  // MX.LDW: one weight row per cycle, last row (k = N-1) first; w_first marks the first row
  input w_valid, input w_first, input [N*16-1:0] w_row, input w_swap, input [6:0] w_krow, input w_fp4,
  input r_valid, input r_acc, input [7:0] r_row, input [31:0] r_alpha, input r_zero,
  // MX.MM / MX.MMZ: one activation row per cycle (BF16: one row every two cycles)
  input a_valid, input [N*16-1:0] a_row, input [7:0] a_rowidx, input a_acc, input [7:0] a_off, input a_z,
  output a_ready,
  // MX.ST (drain port): one accumulator row per cycle
  input st_valid, input st_acc, input [7:0] st_row, output reg [N*32-1:0] st_data, output reg st_out_valid
);
  localparam AW = FP4X2 ? 12 : 10;
  localparam NG = N / 32;                    // weight column groups per block row
  // ---------------- weights: shadow chain + column maximum exponent (BF16)
  wire [15:0] wch [0:N][0:N-1];
  reg [7:0] emax_sh [0:N-1], emax_act [0:N-1];
  genvar k, j;
  generate for (j = 0; j < N; j = j + 1) begin : wtop
    if (FP4X2 == 2) begin : wk4             // scale blocks along K: lane j = {scale(block of rows 2r, 2r+1; col j), codes}
      wire [7:0] sk = w_row[j*16+8 +: 8], cm = w_gmax[j*8 +: 8];
      wire [8:0] dk = {1'b0, cm} - {1'b0, sk};
      assign wch[0][j] = (SKEW ? w_fp4 : mode_fp4) ? ((dk > 9'd15) ? 16'd0 : {4'd0, dk[3:0], w_row[j*16 +: 8]}) : w_row[j*16 +: 16];
    end else if (FP4X2) begin : wf4
      wire [7:0] s0 = w_scl[(j/32)*8 +: 8], s1 = w_scl[(NG + j/32)*8 +: 8], gm = w_gmax[(j/32)*8 +: 8];
      wire [8:0] d0 = {1'b0, gm} - {1'b0, s0}, d1 = {1'b0, gm} - {1'b0, s1};
      wire f0 = d0 > 9'd15, f1 = d1 > 9'd15;
      assign wch[0][j] = mode_fp4 ? {f1 ? 4'd0 : d1[3:0], f0 ? 4'd0 : d0[3:0],
                                     f1 ? 4'd0 : w_row[j*16+4 +: 4], f0 ? 4'd0 : w_row[j*16 +: 4]} : w_row[j*16 +: 16];
    end else begin : wn4
      assign wch[0][j] = w_row[j*16 +: 16];
    end
    always @(posedge clk) begin
      if (w_valid && FP4X2 == 2 && (SKEW ? w_fp4 : mode_fp4)) emax_sh[j] <= w_gmax[j*8 +: 8];
      else if (w_valid && FP4X2 && mode_fp4) emax_sh[j] <= w_gmax[(j/32)*8 +: 8];
      else if (w_valid) emax_sh[j] <= (w_first || w_row[j*16+7 +: 8] > emax_sh[j]) ? w_row[j*16+7 +: 8] : emax_sh[j];
      if (w_swap && !SKEW) emax_act[j] <= emax_sh[j];
    end
  end endgenerate
  // SKEW: per-column delay line of the weight write (valid, cell row, lane), and the swap token delay line
  wire wdv [0:N-1]; wire [6:0] wdk [0:N-1]; wire [15:0] wdd [0:N-1];
  reg [2*N-2:0] swd;
  generate if (SKEW) begin : gskew
    for (j = 0; j < N; j = j + 1) begin : wdl
      if (j == 0) begin : z
        assign wdv[0] = w_valid; assign wdk[0] = w_krow; assign wdd[0] = wch[0][0];
      end else begin : d
        reg [23:0] q [0:j-1]; integer t;
        always @(posedge clk) begin
          q[0] <= {w_valid, w_krow, wch[0][j]};
          for (t = 1; t < j; t = t + 1) q[t] <= q[t-1];
        end
        assign wdv[j] = q[j-1][23]; assign wdk[j] = q[j-1][22:16]; assign wdd[j] = q[j-1][15:0];
      end
    end
  end endgenerate

  // ---------------- BF16 edge converter: row -> (hi, lo) chunks relative to the row maximum
  reg pend;                                  // second (lo) pass of the buffered row is pending
  reg [N*16-1:0] rowbuf; reg [7:0] rb_idx, rb_off; reg rb_acc;
  assign a_ready = !pend;
  reg [7:0] emax_a; integer q;
  always @* begin
    emax_a = 8'd0;
    for (q = 0; q < N; q = q + 1)
      if (a_row[q*16+7 +: 8] > emax_a) emax_a = a_row[q*16+7 +: 8];
  end
  // MXFP4: maximum of the 2N/32 activation block scales of the row
  reg [7:0] emax_s4; integer q4;
  always @* begin
    emax_s4 = 8'd0;
    for (q4 = 0; q4 < N / 16; q4 = q4 + 1)
      if (a_scl[q4*8 +: 8] > emax_s4) emax_s4 = a_scl[q4*8 +: 8];
  end
  reg [7:0] emax_buf;
  reg [AW*N-1:0] lane;                       // converted row entering the skew
  reg lane_v, lane_lo, lane_z, lane_acc, lane_sw; reg [7:0] lane_idx, lane_off, lane_emax;
  integer sd;
  // SKEW: the FP4 mode travels with each row and token (md), so MX.MM of both modes may share the pipeline
  reg [2*N-2:0] md; reg lane_md;
  always @(posedge clk) begin
    lane_sw <= rst ? 1'b0 : (SKEW && w_swap);
    swd[0] <= rst ? 1'b0 : (SKEW && w_swap);
    lane_md <= mode_fp4;
    md[0] <= mode_fp4;
    for (sd = 1; sd < 2 * N - 1; sd = sd + 1) begin swd[sd] <= swd[sd-1]; md[sd] <= md[sd-1]; end
  end
  integer c; reg [7:0] ee; reg [8:0] dd; reg [7:0] mm;
  always @(posedge clk) begin
    if (rst) begin pend <= 0; lane_v <= 0; end
    else if (mode_bf16 && pend) begin        // lo pass of the buffered row
      for (c = 0; c < N; c = c + 1) begin
        ee = rowbuf[c*16+7 +: 8]; dd = {1'b0, emax_buf} - {1'b0, ee}; mm = {1'b1, rowbuf[c*16 +: 7]};
        lane[c*AW +: AW] <= (ee == 0 || dd > 11) ? {AW{1'b0}} : {1'b0, rowbuf[c*16+15], dd[3:0], mm[3:0]};
      end
      lane_v <= 1; lane_lo <= 1; lane_z <= 0; lane_idx <= rb_idx; lane_acc <= rb_acc; lane_off <= rb_off;
      lane_emax <= emax_buf; pend <= 0;
    end else if (a_valid) begin
      if (mode_bf16) begin                   // hi pass now, keep the row for the lo pass
        for (c = 0; c < N; c = c + 1) begin
          ee = a_row[c*16+7 +: 8]; dd = {1'b0, emax_a} - {1'b0, ee}; mm = {1'b1, a_row[c*16 +: 7]};
          lane[c*AW +: AW] <= (ee == 0 || dd > 11) ? {AW{1'b0}} : {1'b1, a_row[c*16+15], dd[3:0], mm[7:4]};
        end
        rowbuf <= a_row; emax_buf <= emax_a; rb_idx <= a_rowidx; rb_acc <= a_acc; rb_off <= a_off; pend <= 1;
        lane_emax <= emax_a;
      end else if (FP4X2 && mode_fp4) begin   // cell row c takes codes 2c, 2c+1 (block c / 16)
        for (c = 0; c < N; c = c + 1) begin
          dd = {1'b0, emax_s4} - {1'b0, a_scl[(c/16)*8 +: 8]};
          lane[c*AW +: AW] <= (dd > 15) ? {AW{1'b0}} : {dd[3:0], a_row[c*16 +: 8]};
        end
        lane_emax <= emax_s4;
      end else begin
        for (c = 0; c < N; c = c + 1) lane[c*AW +: AW] <= {2'b0, a_row[c*16 +: 8]};
        lane_emax <= 0;
      end
      lane_v <= 1; lane_lo <= 0; lane_z <= a_z; lane_idx <= a_rowidx; lane_acc <= a_acc; lane_off <= a_off;
    end else lane_v <= 0;
  end

  // ---------------- input skew: row k of the array sees element k delayed by k cycles
  wire [AW-1:0] ain [0:N-1];
  generate for (k = 0; k < N; k = k + 1) begin : skew
    if (k == 0) begin : d0
      assign ain[0] = lane_v ? lane[0 +: AW] : {AW{1'b0}};
    end else begin : dk
      reg [AW-1:0] sr [0:k-1]; integer t;
      always @(posedge clk) begin
        sr[0] <= lane_v ? lane[k*AW +: AW] : {AW{1'b0}};
        for (t = 1; t < k; t = t + 1) sr[t] <= sr[t-1];
      end
      assign ain[k] = sr[k-1];
    end
  end endgenerate

  // ---------------- the array
  wire [AW-1:0] ah [0:N-1][0:N];
  wire signed [PSUM-1:0] pv [0:N][0:N-1];
  generate for (k = 0; k < N; k = k + 1) begin : row
    assign ah[k][0] = ain[k];
    for (j = 0; j < N; j = j + 1) begin : col
      if (k == 0) begin : top
        assign pv[0][j] = {PSUM{1'b0}};
      end
      xcry_pe #(.BF16(BF16), .PSUM(PSUM), .AW(AW), .FP4X2(FP4X2)) pe (.clk(clk), .a_in(ah[k][j]), .a_out(ah[k][j+1]),
        .p_in(pv[k][j]), .p_out(pv[k+1][j]), .w_load(SKEW ? (wdv[j] && wdk[j] == k) : w_valid), .w_in(SKEW ? wdd[j] : wch[k][j]), .w_chain(wch[k+1][j]),
        .w_swap(SKEW ? swd[k+j] : w_swap), .col_emax(emax_sh[j]), .mode_bf16(mode_bf16), .mode_fp4(SKEW ? md[k+j] : mode_fp4));
    end
  end endgenerate

  // ---------------- row tags: (N-1)-cycle delay at column 0, then one column per cycle along the bottom
  localparam TW = 1 + 1 + 1 + 1 + 8 + 8 + 8 + 1 + 1;   // valid, lo, z, acc, row, off, emax_a, mode, swap token
  wire [TW-1:0] tag_in = {lane_v, lane_lo, lane_z, lane_acc, lane_idx, lane_off, lane_emax, lane_md, lane_sw};
  reg [TW-1:0] tdel [0:N-1];
  reg [TW-1:0] tcol [0:N-1];
  integer t2;
  always @(posedge clk) begin
    tdel[0] <= tag_in;
    for (t2 = 1; t2 < N; t2 = t2 + 1) tdel[t2] <= tdel[t2-1];
    tcol[0] <= tdel[N-2];
    for (t2 = 1; t2 < N; t2 = t2 + 1) tcol[t2] <= tcol[t2-1];
  end

  // ---------------- accumulators and drain port
  generate for (j = 0; j < N; j = j + 1) begin : accu
    reg [31:0] mem [0:511];
    wire [TW-1:0] tg = tcol[j];
    wire tv = tg[TW-1], tlo = tg[TW-2], tz = tg[TW-3], tacc = tg[TW-4];
    wire [7:0] trow = tg[25:18], toff = tg[17:10], tem = tg[9:2];
    wire tm4 = SKEW ? tg[1] : mode_fp4;
    // SKEW: the column maximum weight exponent of each SWAP waits in a 2-entry FIFO until the token reaches the bottom
    reg [7:0] ef [0:1]; reg [1:0] ecnt;
    always @(posedge clk) begin
      if (rst) ecnt <= 0;
      else if (SKEW) begin
        if (w_swap && tg[0]) begin ef[ecnt - 1] <= emax_sh[j]; emax_act[j] <= ef[0]; if (ecnt == 2) ef[0] <= ef[1]; end
        else if (w_swap) begin ef[ecnt] <= emax_sh[j]; ecnt <= ecnt + 1; end
        else if (tg[0]) begin emax_act[j] <= ef[0]; ef[0] <= ef[1]; ecnt <= ecnt - 1; end
      end
    end
    // FP4: sum x 2^(Ea + Ew - 2 - 30), Ea, Ew = E8M0 maxima - 127
    wire signed [10:0] x = mode_bf16 ? ($signed({3'b0, tem}) + $signed({3'b0, emax_act[j]}) - 11'sd290) :
                           (FP4X2 && tm4) ? ($signed({3'b0, tem}) + $signed({3'b0, emax_act[j]}) - 11'sd286) : -11'sd18;
    wire [31:0] f, sum;
    wire [8:0] addr = {tacc, 8'd0} + toff + trow;
    xcry_int2fp #(.W(PSUM)) cv (.v(pv[N][j]), .x(x), .f(f));
    xcry_fadd ad (.a((tz && !tlo) ? 32'd0 : mem[addr]), .b(f), .y(sum));
    wire [8:0] raddr = {r_acc, 8'd0} + r_row;
    wire [31:0] rsc;
    xcry_fmul_rn rm (.a(mem[raddr]), .b(r_alpha), .y(rsc));
    always @(posedge clk) begin
      if (tv) mem[addr] <= sum;
      if (r_valid) mem[raddr] <= r_zero ? 32'd0 : rsc;
      if (st_valid) st_data[j*32 +: 32] <= mem[{st_acc, 8'd0} + st_row];
    end
  end endgenerate
  always @(posedge clk) st_out_valid <= st_valid;
endmodule
