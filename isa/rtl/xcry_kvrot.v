// Xcry_Zkvrot (P-012, Q-027): rotation lanes for RoPE in the DMA path — area estimate only, not part of the tile.
// One lane rotates one pair (lo, hi) of a key by (cos, sin) per cycle:
//   lo' = lo * cos - hi * sin,   hi' = hi * cos + lo * sin
// Operands are FP32 bit patterns (the DMA converter widens FP8 / BF16 keys and the BF16 sin / cos table entries).
// NARROW = 1: BF16 operands (low 16 mantissa bits tied to zero) and a BF16 result, so synthesis drops the unused
// multiplier and adder bits; NARROW = 0: full FP32 (upper bound). Uses the truncating helpers of fp32.v.
module xcry_kvrot_lane #(parameter NARROW = 1) (
  input clk,
  input [31:0] lo, input [31:0] hi, input [31:0] c, input [31:0] s,
  output reg [31:0] lo_o, output reg [31:0] hi_o
);
  wire [31:0] m = NARROW ? 32'hFFFF0000 : 32'hFFFFFFFF;
  wire [31:0] a = lo & m, b = hi & m, cc = c & m, ss = s & m;
  wire [31:0] p0, p1, p2, p3, r0, r1;
  xcry_fmul u0 (.a(a), .b(cc), .y(p0));
  xcry_fmul u1 (.a(b), .b(ss), .y(p1));
  xcry_fmul u2 (.a(b), .b(cc), .y(p2));
  xcry_fmul u3 (.a(a), .b(ss), .y(p3));
  xcry_fadd u4 (.a(p0), .b({~p1[31], p1[30:0]}), .y(r0));
  xcry_fadd u5 (.a(p2), .b(p3), .y(r1));
  always @(posedge clk) begin
    lo_o <= r0 & m;
    hi_o <= r1 & m;
  end
endmodule

// P lanes side by side (P pairs per cycle).
module xcry_kvrot #(parameter P = 16, parameter NARROW = 1) (
  input clk,
  input [32*P-1:0] lo, input [32*P-1:0] hi, input [32*P-1:0] c, input [32*P-1:0] s,
  output [32*P-1:0] lo_o, output [32*P-1:0] hi_o
);
  genvar i;
  generate for (i = 0; i < P; i = i + 1) begin : g
    xcry_kvrot_lane #(.NARROW(NARROW)) l (.clk(clk), .lo(lo[32*i+:32]), .hi(hi[32*i+:32]), .c(c[32*i+:32]),
                                          .s(s[32*i+:32]), .lo_o(lo_o[32*i+:32]), .hi_o(hi_o[32*i+:32]));
  end endgenerate
endmodule
