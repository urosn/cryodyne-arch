// Xcry 0.3.6 RTL: processing element of the MX systolic array (weight-stationary).
// FP8 E4M3 x E4M3 products are aligned to fixed point (LSB 2^-18) and added to the column partial sum.
// BF16=1 adds the 0.3.1 BF16 mode in two passes: the weight keeps its 8-bit mantissa; the activation
// arrives as a 4-bit mantissa chunk (high pass, then low pass) with an exponent relative to the row
// maximum; the weight exponent is made relative to its column maximum at SWAP. Exponents more than
// 11 below the block maximum flush to zero (estimate of the numerical cost in tests).
// a_in (BF16=1): {hi, sign, rel_exp[3:0], mant[3:0]}  (10 bits); FP8 mode uses a_in[7:0] = E4M3.
// 0.3.6 (task 20c, D-010 / D-011): the D-010 cell is BF16=0 (16-bit operands run as FP8 hi/lo passes, which the
// array sees as plain FP8). FP4X2=1 adds MXFP4 x MXFP4 with two products per cell per cycle: the cell holds the
// weights of rows k = 2r and 2r+1, and the activation lane carries the matching two E2M1 codes.
//   a_in (FP4):  {ra[3:0], c1[3:0], c0[3:0]}            ra = row block-scale exponent below the row maximum
//   w_act (FP4): {rw1[3:0], rw0[3:0], c1[3:0], c0[3:0]}  rw = block-scale exponent below the column maximum
// Product i = v(a_ci) * v(w_ci) << (30 - ra - rwi), v(code) = 2 x |E2M1 value| (0..12). Scales more than 15
// binades below the maximum flush to zero at the array edge. The sum of 128 products fits PSUM = 46.
// FP4X2=1 follows the 0.3.5 memory layout (weight scale blocks along N, so the two weights of a cell have two
// scales); FP4X2=2 assumes weight scale blocks along K (OCP MX, weights stored N x K), one scale per cell.
module xcry_pe #(parameter BF16 = 1, parameter PSUM = 46, parameter AW = 10, parameter FP4X2 = 0) (
  input clk,
  input [AW-1:0] a_in, output reg [AW-1:0] a_out,
  input signed [PSUM-1:0] p_in, output reg signed [PSUM-1:0] p_out,
  input w_load, input [15:0] w_in, output [15:0] w_chain,
  input w_swap, input [7:0] col_emax, input mode_bf16, input mode_fp4
);
  reg [15:0] w_sh;                       // shadow (double buffer), loaded through the column chain
  reg [15:0] w_act;                      // FP8: E4M3 in [7:0]; BF16: {s, rel[3:0], mant[7:0]} in [12:0]
  assign w_chain = w_sh;
  always @(posedge clk) if (w_load) w_sh <= w_in;
  generate if (BF16) begin : gsw
    wire [8:0] d = {1'b0, col_emax} - {1'b0, w_sh[14:7]};
    wire flush = d > 9'd11 || w_sh[14:7] == 8'd0;
    always @(posedge clk) if (w_swap)
      w_act <= mode_bf16 ? {3'b0, w_sh[15], flush ? 4'd0 : d[3:0], flush ? 8'd0 : {1'b1, w_sh[6:0]}} :
               (FP4X2 && mode_fp4) ? w_sh : {8'd0, w_sh[7:0]};
  end else begin : gs8
    always @(posedge clk) if (w_swap) w_act <= (FP4X2 && mode_fp4) ? w_sh : {8'd0, w_sh[7:0]};
  end endgenerate

  // ---- FP8 E4M3 product (subnormals: exponent field 0 means 2^-6 without hidden bit)
  wire [3:0] ea = a_in[6:3], ew = w_act[6:3];
  wire [3:0] ma = {|ea, a_in[2:0]}, mw = {|ew, w_act[2:0]};
  wire [4:0] sh8 = (ea == 0 ? 5'd1 : {1'b0, ea}) + (ew == 0 ? 5'd1 : {1'b0, ew}) - 5'd2;   // 0..28
  wire [7:0] mp8 = ma * mw;
  wire [PSUM-1:0] fx8 = {{(PSUM-8){1'b0}}, mp8} << sh8;
  wire s8 = a_in[7] ^ w_act[7];
  wire signed [PSUM-1:0] prod, prod8;
  // ---- MXFP4 x2: two E2M1 x E2M1 products, each shifted by its block-scale exponents
  function [3:0] v2(input [2:0] c);     // 2 x |value|: 0,1,2,3,4,6,8,12
    v2 = (c[2:1] == 2'd0) ? {3'b0, c[0]} : ({2'b0, 1'b1, c[0]} << (c[2:1] - 2'd1));
  endfunction
  wire signed [PSUM-1:0] prod4;
  generate if (FP4X2 == 2) begin : gk4
    // weight scale blocks along K (OCP MX): both weights of the cell share rw, so one shift (30 - ra - rw) for the
    // pair, on the shifter of the FP8 product. w_act (FP4): {4'b0, rw[3:0], c1[3:0], c0[3:0]}
    wire [7:0] q0 = v2(a_in[2:0]) * v2(w_act[2:0]), q1 = v2(a_in[6:4]) * v2(w_act[6:4]);
    wire signed [9:0] i0 = (a_in[3] ^ w_act[3]) ? -$signed({2'b0, q0}) : $signed({2'b0, q0});
    wire signed [9:0] i1 = (a_in[7] ^ w_act[7]) ? -$signed({2'b0, q1}) : $signed({2'b0, q1});
    wire signed [9:0] u8 = s8 ? -$signed({2'b0, mp8}) : $signed({2'b0, mp8});
    wire signed [9:0] u = mode_fp4 ? i0 + i1 : u8;
    wire [4:0] sh = mode_fp4 ? (5'd30 - {1'b0, a_in[11:8]} - {1'b0, w_act[11:8]}) : sh8;
    wire signed [PSUM-1:0] ue = u;
    assign prod4 = ue <<< sh;
    assign prod = (BF16 && mode_bf16) ? prod8 : prod4;
  end else if (FP4X2) begin : gf4
    // inner sum at the weight exponents (25 bits), then one shifter shared with the FP8 product:
    // FP8: (+-mp8) << sh8 (0..28); FP4: (+-q0 << (15 - rw0) +- q1 << (15 - rw1)) << (15 - ra)
    wire [7:0] q0 = v2(a_in[2:0]) * v2(w_act[2:0]), q1 = v2(a_in[6:4]) * v2(w_act[6:4]);
    wire [22:0] t0 = {15'd0, q0} << (4'd15 - w_act[11:8]), t1 = {15'd0, q1} << (4'd15 - w_act[15:12]);
    wire signed [24:0] u0 = (a_in[3] ^ w_act[3]) ? -$signed({2'b0, t0}) : $signed({2'b0, t0});
    wire signed [24:0] u1 = (a_in[7] ^ w_act[7]) ? -$signed({2'b0, t1}) : $signed({2'b0, t1});
    wire signed [24:0] u8 = s8 ? -$signed({17'd0, mp8}) : $signed({17'd0, mp8});
    wire signed [24:0] u = mode_fp4 ? u0 + u1 : u8;
    wire [4:0] sh = mode_fp4 ? (5'd15 - {1'b0, a_in[11:8]}) : sh8;
    wire signed [PSUM-1:0] ue = u;          // sign extension
    assign prod4 = ue <<< sh;
    assign prod = (BF16 && mode_bf16) ? prod8 : prod4;
  end else begin : gn4
    assign prod4 = {PSUM{1'b0}};
    assign prod = prod8;
  end endgenerate
  generate if (BF16) begin : gb
    // ---- BF16 pass: 8-bit weight mantissa x 4-bit activation chunk, shift (11-rw)+(11-ra)+4*hi
    wire [11:0] mpb = w_act[7:0] * a_in[3:0];
    wire [5:0] shb = 6'd22 - w_act[11:8] - a_in[7:4] + (a_in[9] ? 6'd4 : 6'd0);
    wire [PSUM-1:0] fxb = {{(PSUM-12){1'b0}}, mpb} << shb;
    wire sb = a_in[8] ^ w_act[12];
    wire [PSUM-1:0] mag = mode_bf16 ? fxb : fx8;
    wire sg = mode_bf16 ? sb : s8;
    assign prod8 = sg ? -$signed(mag) : $signed(mag);
  end else begin : g8
    assign prod8 = s8 ? -$signed(fx8) : $signed(fx8);
  end endgenerate
  always @(posedge clk) begin
    a_out <= a_in;
    p_out <= p_in + prod;
  end
endmodule
