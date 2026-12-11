// Xcry 0.3.2 RTL: processing element of the MX systolic array (weight-stationary).
// FP8 E4M3 x E4M3 products are aligned to fixed point (LSB 2^-18) and added to the column partial sum.
// BF16=1 adds the 0.3.1 BF16 mode in two passes: the weight keeps its 8-bit mantissa; the activation
// arrives as a 4-bit mantissa chunk (high pass, then low pass) with an exponent relative to the row
// maximum; the weight exponent is made relative to its column maximum at SWAP. Exponents more than
// 11 below the block maximum flush to zero (estimate of the numerical cost in tests).
// a_in (BF16=1): {hi, sign, rel_exp[3:0], mant[3:0]}  (10 bits); FP8 mode uses a_in[7:0] = E4M3.
module xcry_pe #(parameter BF16 = 1, parameter PSUM = 46, parameter AW = 10) (
  input clk,
  input [AW-1:0] a_in, output reg [AW-1:0] a_out,
  input signed [PSUM-1:0] p_in, output reg signed [PSUM-1:0] p_out,
  input w_load, input [15:0] w_in, output [15:0] w_chain,
  input w_swap, input [7:0] col_emax, input mode_bf16
);
  reg [15:0] w_sh;                       // shadow (double buffer), loaded through the column chain
  reg [15:0] w_act;                      // FP8: E4M3 in [7:0]; BF16: {s, rel[3:0], mant[7:0]} in [12:0]
  assign w_chain = w_sh;
  always @(posedge clk) if (w_load) w_sh <= w_in;
  generate if (BF16) begin : gsw
    wire [8:0] d = {1'b0, col_emax} - {1'b0, w_sh[14:7]};
    wire flush = d > 9'd11 || w_sh[14:7] == 8'd0;
    always @(posedge clk) if (w_swap)
      w_act <= mode_bf16 ? {3'b0, w_sh[15], flush ? 4'd0 : d[3:0], flush ? 8'd0 : {1'b1, w_sh[6:0]}} : {8'd0, w_sh[7:0]};
  end else begin : gs8
    always @(posedge clk) if (w_swap) w_act <= {8'd0, w_sh[7:0]};
  end endgenerate

  // ---- FP8 E4M3 product (subnormals: exponent field 0 means 2^-6 without hidden bit)
  wire [3:0] ea = a_in[6:3], ew = w_act[6:3];
  wire [3:0] ma = {|ea, a_in[2:0]}, mw = {|ew, w_act[2:0]};
  wire [4:0] sh8 = (ea == 0 ? 5'd1 : {1'b0, ea}) + (ew == 0 ? 5'd1 : {1'b0, ew}) - 5'd2;   // 0..28
  wire [7:0] mp8 = ma * mw;
  wire [PSUM-1:0] fx8 = {{(PSUM-8){1'b0}}, mp8} << sh8;
  wire s8 = a_in[7] ^ w_act[7];
  wire signed [PSUM-1:0] prod;
  generate if (BF16) begin : gb
    // ---- BF16 pass: 8-bit weight mantissa x 4-bit activation chunk, shift (11-rw)+(11-ra)+4*hi
    wire [11:0] mpb = w_act[7:0] * a_in[3:0];
    wire [5:0] shb = 6'd22 - w_act[11:8] - a_in[7:4] + (a_in[9] ? 6'd4 : 6'd0);
    wire [PSUM-1:0] fxb = {{(PSUM-12){1'b0}}, mpb} << shb;
    wire sb = a_in[8] ^ w_act[12];
    wire [PSUM-1:0] mag = mode_bf16 ? fxb : fx8;
    wire sg = mode_bf16 ? sb : s8;
    assign prod = sg ? -$signed(mag) : $signed(mag);
  end else begin : g8
    assign prod = s8 ? -$signed(fx8) : $signed(fx8);
  end endgenerate
  always @(posedge clk) begin
    a_out <= a_in;
    p_out <= p_in + prod;
  end
endmodule
