// Xcry 0.3.7 (task 39): PE variant for area only: FP8 + NVFP4 x2 with scale blocks along K (D-013).
// NVFP4 scales are E4M3, so a scale is 2^e x (1 + m/8): the edge turns e into an exponent below the block maximum
// (as for MXFP4) and the cell multiplies the two scale mantissas (4 x 4 bits) with the sum of its two E2M1
// products. Lanes: a_in = {ma[2:0], ra[RB-1:0], c1, c0}, w_act = {mw[2:0], rw[RB-1:0], c1, c0}.
// RB = 4 (15 binades, PSUM 56) or RB = 3 (7 binades, PSUM 48). Not co-simulated (no NVFP4 path in xcry_mx).
module xcry_pe_nv4 #(parameter RB = 4, parameter PSUM = 56) (
  input clk,
  input [11+RB-1:0] a_in, output reg [11+RB-1:0] a_out,
  input signed [PSUM-1:0] p_in, output reg signed [PSUM-1:0] p_out,
  input w_load, input [15:0] w_in, output [15:0] w_chain, input w_swap, input mode_fp4
);
  localparam W = 11 + RB;
  reg [15:0] w_sh; reg [W-1:0] w_act;
  assign w_chain = w_sh;
  always @(posedge clk) if (w_load) w_sh <= w_in;
  always @(posedge clk) if (w_swap) w_act <= mode_fp4 ? w_sh[W-1:0] : {{(W-8){1'b0}}, w_sh[7:0]};
  function [3:0] v2(input [2:0] c);
    v2 = (c[2:1] == 2'd0) ? {3'b0, c[0]} : ({2'b0, 1'b1, c[0]} << (c[2:1] - 2'd1));
  endfunction
  // FP8 E4M3 product
  wire [3:0] ea = a_in[6:3], ew = w_act[6:3];
  wire [3:0] ma = {|ea, a_in[2:0]}, mw = {|ew, w_act[2:0]};
  wire [4:0] sh8 = (ea == 0 ? 5'd1 : {1'b0, ea}) + (ew == 0 ? 5'd1 : {1'b0, ew}) - 5'd2;
  wire [7:0] mp8 = ma * mw;
  wire s8 = a_in[7] ^ w_act[7];
  // NVFP4: (+-q0 +- q1) x (8 + ma_s)(8 + mw_s), shift (2 (2^RB - 1) - ra - rw)
  wire [7:0] q0 = v2(a_in[2:0]) * v2(w_act[2:0]), q1 = v2(a_in[6:4]) * v2(w_act[6:4]);
  wire signed [9:0] i0 = (a_in[3] ^ w_act[3]) ? -$signed({2'b0, q0}) : $signed({2'b0, q0});
  wire signed [9:0] i1 = (a_in[7] ^ w_act[7]) ? -$signed({2'b0, q1}) : $signed({2'b0, q1});
  wire [7:0] sm = {1'b1, a_in[W-1 -: 3]} * {1'b1, w_act[W-1 -: 3]};
  wire signed [18:0] in4 = (i0 + i1) * $signed({1'b0, sm});
  wire signed [18:0] u8 = s8 ? -$signed({11'd0, mp8}) : $signed({11'd0, mp8});
  wire signed [18:0] u = mode_fp4 ? in4 : u8;
  wire [5:0] sh4 = 2 * ((1 << RB) - 1) - a_in[8 +: RB] - w_act[8 +: RB];
  wire [5:0] sh = mode_fp4 ? sh4 : {1'b0, sh8};
  wire signed [PSUM-1:0] ue = u;
  always @(posedge clk) begin
    a_out <= a_in;
    p_out <= p_in + (ue <<< sh);
  end
endmodule
