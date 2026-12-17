// Xcry 0.3.7 RTL (task 20g): vector unit of a tile, 64 lanes x FP32, 32 registers, vector length vl (VSETVL).
// Synchronous to the core (xcrysim: the core waits): the core hands over one instruction with its operands
// (x[rs1], x[rs2], f[rs1], td[rs1]) and gets done with an x or f result. Arithmetic is FP32 with round to nearest
// even (xcry_fadd_rn / xcry_fmul_rn, the same cells as the MX.ST epilogue), so VADD / VSUB / VMUL / VFMA (two
// roundings, as numpy) / VMAX / VMIN / compares / VSEL / VQRES / VBCAST / VREDMAX / VREDARGMAX and VREDSUM (the
// numpy pairwise order: 8 partial sums, then a fixed tree) match xcrysim bit for bit; VEXP, VRCP, VRSQRT, VSILU,
// VGELU use the 64-entry tables + Newton steps of the epilogue (relative error ~1e-6 .. 2e-5). Subnormal results
// flush to zero. VLD / VST: any descriptor (strided, layout T), FP32 / BF16 / FP8 E4M3 (VLD also FP16, FP8 E5M2,
// INT8), two 64-byte SRAM ports (128 B/cycle). VQUANT.NV4: per 16 lanes amax / 6 -> FP8 scale (FP32 division,
// RNE), codes = E2M1 RNE of v / scale, one block per cycle. VTOPK: 16 selection steps over the 16 + vl candidates.
// Prototype: every lane operation is one combinational cycle (xcrysim charges 4 for transcendentals).
// Rev E (task 85, Xcry_Zsparse): VHIST (8 histogram lanes, 8 cycles of bins + 8 cycles adding the counts to v[rd]) and
// VCMPRS (stream compaction of the v0 lanes into a U32 table, written through the VST path, 4 bytes per element).
// The core traps both ILLEGAL on rev D; the unit itself does not know the revision.
module xcry_rsqrt (input [31:0] x, output [31:0] y);
  function [31:0] rsqrt_lut(input [6:0] k);
    case (k)
      7'd0: rsqrt_lut = 32'h3F7F017E;
      7'd1: rsqrt_lut = 32'h3F7D0D3E;
      7'd2: rsqrt_lut = 32'h3F7B2452;
      7'd3: rsqrt_lut = 32'h3F79464E;
      7'd4: rsqrt_lut = 32'h3F7772CB;
      7'd5: rsqrt_lut = 32'h3F75A969;
      7'd6: rsqrt_lut = 32'h3F73E9CB;
      7'd7: rsqrt_lut = 32'h3F723399;
      7'd8: rsqrt_lut = 32'h3F708681;
      7'd9: rsqrt_lut = 32'h3F6EE232;
      7'd10: rsqrt_lut = 32'h3F6D4660;
      7'd11: rsqrt_lut = 32'h3F6BB2C5;
      7'd12: rsqrt_lut = 32'h3F6A271A;
      7'd13: rsqrt_lut = 32'h3F68A31D;
      7'd14: rsqrt_lut = 32'h3F672691;
      7'd15: rsqrt_lut = 32'h3F65B139;
      7'd16: rsqrt_lut = 32'h3F6442DB;
      7'd17: rsqrt_lut = 32'h3F62DB41;
      7'd18: rsqrt_lut = 32'h3F617A36;
      7'd19: rsqrt_lut = 32'h3F601F87;
      7'd20: rsqrt_lut = 32'h3F5ECB04;
      7'd21: rsqrt_lut = 32'h3F5D7C7F;
      7'd22: rsqrt_lut = 32'h3F5C33CC;
      7'd23: rsqrt_lut = 32'h3F5AF0BF;
      7'd24: rsqrt_lut = 32'h3F59B330;
      7'd25: rsqrt_lut = 32'h3F587AF7;
      7'd26: rsqrt_lut = 32'h3F5747EE;
      7'd27: rsqrt_lut = 32'h3F5619F2;
      7'd28: rsqrt_lut = 32'h3F54F0DF;
      7'd29: rsqrt_lut = 32'h3F53CC93;
      7'd30: rsqrt_lut = 32'h3F52ACEE;
      7'd31: rsqrt_lut = 32'h3F5191D1;
      7'd32: rsqrt_lut = 32'h3F507B1D;
      7'd33: rsqrt_lut = 32'h3F4F68B6;
      7'd34: rsqrt_lut = 32'h3F4E5A7F;
      7'd35: rsqrt_lut = 32'h3F4D505E;
      7'd36: rsqrt_lut = 32'h3F4C4A38;
      7'd37: rsqrt_lut = 32'h3F4B47F4;
      7'd38: rsqrt_lut = 32'h3F4A497A;
      7'd39: rsqrt_lut = 32'h3F494EB3;
      7'd40: rsqrt_lut = 32'h3F485787;
      7'd41: rsqrt_lut = 32'h3F4763E2;
      7'd42: rsqrt_lut = 32'h3F4673AC;
      7'd43: rsqrt_lut = 32'h3F4586D3;
      7'd44: rsqrt_lut = 32'h3F449D42;
      7'd45: rsqrt_lut = 32'h3F43B6E6;
      7'd46: rsqrt_lut = 32'h3F42D3AD;
      7'd47: rsqrt_lut = 32'h3F41F383;
      7'd48: rsqrt_lut = 32'h3F411659;
      7'd49: rsqrt_lut = 32'h3F403C1C;
      7'd50: rsqrt_lut = 32'h3F3F64BD;
      7'd51: rsqrt_lut = 32'h3F3E902C;
      7'd52: rsqrt_lut = 32'h3F3DBE58;
      7'd53: rsqrt_lut = 32'h3F3CEF34;
      7'd54: rsqrt_lut = 32'h3F3C22B1;
      7'd55: rsqrt_lut = 32'h3F3B58C0;
      7'd56: rsqrt_lut = 32'h3F3A9154;
      7'd57: rsqrt_lut = 32'h3F39CC60;
      7'd58: rsqrt_lut = 32'h3F3909D6;
      7'd59: rsqrt_lut = 32'h3F3849AA;
      7'd60: rsqrt_lut = 32'h3F378BD0;
      7'd61: rsqrt_lut = 32'h3F36D03D;
      7'd62: rsqrt_lut = 32'h3F3616E4;
      7'd63: rsqrt_lut = 32'h3F355FBA;
      7'd64: rsqrt_lut = 32'h3F3450FC;
      7'd65: rsqrt_lut = 32'h3F32EF41;
      7'd66: rsqrt_lut = 32'h3F319589;
      7'd67: rsqrt_lut = 32'h3F304387;
      7'd68: rsqrt_lut = 32'h3F2EF8F2;
      7'd69: rsqrt_lut = 32'h3F2DB587;
      7'd70: rsqrt_lut = 32'h3F2C7904;
      7'd71: rsqrt_lut = 32'h3F2B432A;
      7'd72: rsqrt_lut = 32'h3F2A13C0;
      7'd73: rsqrt_lut = 32'h3F28EA8C;
      7'd74: rsqrt_lut = 32'h3F27C759;
      7'd75: rsqrt_lut = 32'h3F26A9F4;
      7'd76: rsqrt_lut = 32'h3F25922C;
      7'd77: rsqrt_lut = 32'h3F247FD3;
      7'd78: rsqrt_lut = 32'h3F2372BD;
      7'd79: rsqrt_lut = 32'h3F226ABE;
      7'd80: rsqrt_lut = 32'h3F2167AF;
      7'd81: rsqrt_lut = 32'h3F206968;
      7'd82: rsqrt_lut = 32'h3F1F6FC4;
      7'd83: rsqrt_lut = 32'h3F1E7AA0;
      7'd84: rsqrt_lut = 32'h3F1D89D9;
      7'd85: rsqrt_lut = 32'h3F1C9D4E;
      7'd86: rsqrt_lut = 32'h3F1BB4E1;
      7'd87: rsqrt_lut = 32'h3F1AD073;
      7'd88: rsqrt_lut = 32'h3F19EFE6;
      7'd89: rsqrt_lut = 32'h3F191320;
      7'd90: rsqrt_lut = 32'h3F183A05;
      7'd91: rsqrt_lut = 32'h3F17647C;
      7'd92: rsqrt_lut = 32'h3F16926C;
      7'd93: rsqrt_lut = 32'h3F15C3BC;
      7'd94: rsqrt_lut = 32'h3F14F857;
      7'd95: rsqrt_lut = 32'h3F143026;
      7'd96: rsqrt_lut = 32'h3F136B13;
      7'd97: rsqrt_lut = 32'h3F12A90B;
      7'd98: rsqrt_lut = 32'h3F11E9F9;
      7'd99: rsqrt_lut = 32'h3F112DCA;
      7'd100: rsqrt_lut = 32'h3F10746D;
      7'd101: rsqrt_lut = 32'h3F0FBDCE;
      7'd102: rsqrt_lut = 32'h3F0F09DD;
      7'd103: rsqrt_lut = 32'h3F0E5889;
      7'd104: rsqrt_lut = 32'h3F0DA9C2;
      7'd105: rsqrt_lut = 32'h3F0CFD79;
      7'd106: rsqrt_lut = 32'h3F0C539F;
      7'd107: rsqrt_lut = 32'h3F0BAC25;
      7'd108: rsqrt_lut = 32'h3F0B06FD;
      7'd109: rsqrt_lut = 32'h3F0A641A;
      7'd110: rsqrt_lut = 32'h3F09C36D;
      7'd111: rsqrt_lut = 32'h3F0924EC;
      7'd112: rsqrt_lut = 32'h3F088889;
      7'd113: rsqrt_lut = 32'h3F07EE37;
      7'd114: rsqrt_lut = 32'h3F0755ED;
      7'd115: rsqrt_lut = 32'h3F06BF9E;
      7'd116: rsqrt_lut = 32'h3F062B40;
      7'd117: rsqrt_lut = 32'h3F0598C7;
      7'd118: rsqrt_lut = 32'h3F05082A;
      7'd119: rsqrt_lut = 32'h3F04795F;
      7'd120: rsqrt_lut = 32'h3F03EC5C;
      7'd121: rsqrt_lut = 32'h3F036117;
      7'd122: rsqrt_lut = 32'h3F02D788;
      7'd123: rsqrt_lut = 32'h3F024FA6;
      7'd124: rsqrt_lut = 32'h3F01C967;
      7'd125: rsqrt_lut = 32'h3F0144C4;
      7'd126: rsqrt_lut = 32'h3F00C1B4;
      7'd127: rsqrt_lut = 32'h3F004030;
    endcase
  endfunction
  wire signed [8:0] e = {1'b0, x[30:23]} - 9'sd127;
  wire [31:0] r = rsqrt_lut({e[0], x[22:17]});
  wire signed [8:0] eh = e >>> 1;
  wire [31:0] y0 = (x[30:23] == 0) ? 32'h7F800000 : {1'b0, r[30:23] - eh[7:0], r[22:0]};
  wire [31:0] hx, a0, b0, c0, y1, a1, b1, c1;
  xcry_fmul_rn h (.a(x), .b(32'h3F000000), .y(hx));             // x / 2
  xcry_fmul_rn m0 (.a(y0), .b(y0), .y(a0));
  xcry_fmul_rn m1 (.a(hx), .b(a0), .y(b0));
  xcry_fadd_rn s0 (.a(32'h3FC00000), .b({~b0[31], b0[30:0]}), .y(c0));
  xcry_fmul_rn m2 (.a(y0), .b(c0), .y(y1));
  xcry_fmul_rn m3 (.a(y1), .b(y1), .y(a1));
  xcry_fmul_rn m4 (.a(hx), .b(a1), .y(b1));
  xcry_fadd_rn s1 (.a(32'h3FC00000), .b({~b1[31], b1[30:0]}), .y(c1));
  wire [31:0] y2;
  xcry_fmul_rn m5 (.a(y1), .b(c1), .y(y2));
  assign y = (x[30:23] == 0) ? 32'h7F800000 : y2;
endmodule

// FP32 division with round to nearest even (normal operands; subnormal results flush to zero)
module xcry_fdiv_rn (input [31:0] a, input [31:0] b, output reg [31:0] y);
  reg [49:0] num; reg [26:0] q; reg [23:0] rm, m; reg g, st; reg signed [10:0] e;
  always @* begin
    num = 0; q = 0; rm = 0; m = 0; g = 0; st = 0; e = 0;   // temporaries: no latch (20m lint)
    if (a[30:23] == 0) y = {a[31] ^ b[31], 31'd0};
    else if (b[30:23] == 0) y = {a[31] ^ b[31], 8'hFF, 23'd0};
    else begin
      num = {1'b1, a[22:0], 26'd0};
      q = num / {1'b1, b[22:0]};
      rm = num % {1'b1, b[22:0]};
      e = $signed({3'b0, a[30:23]}) - $signed({3'b0, b[30:23]}) + 11'sd127;
      if (q[26]) begin m = q[26:3]; g = q[2]; st = |q[1:0] || rm != 0; end
      else begin m = q[25:2]; g = q[1]; st = q[0] || rm != 0; e = e - 1; end
      if (g && (st || m[0])) begin
        if (m == 24'hFFFFFF) begin m = 24'h800000; e = e + 1; end else m = m + 1;
      end
      if (e <= 0) y = {a[31] ^ b[31], 31'd0};
      else if (e >= 255) y = {a[31] ^ b[31], 8'hFF, 23'd0};
      else y = {a[31] ^ b[31], e[7:0], m[22:0]};
    end
  end
endmodule

// FP32 value of one element from its bytes (FP32, BF16, FP16, FP8 E4M3 / E5M2, INT8), as xcrysim fp.from_bytes
module xcry_ldcvt (input [3:0] dt, input [31:0] raw, output [31:0] y);
  function [22:0] sh23(input [31:0] v, input integer n);
    reg [31:0] t; begin t = v << n; sh23 = t[22:0]; end
  endfunction
  // FP32 value of an element from its bytes
  function [31:0] ld_cvt(input [3:0] dt, input [31:0] raw);
    reg [7:0] b8; reg [15:0] h; integer s, k;
    begin
      case (dt)
        4'd0: ld_cvt = raw;
        4'd1: ld_cvt = {raw[15:0], 16'd0};
        4'd2: begin h = raw[15:0];                                  // FP16 (subnormals exact)
          if (h[14:10] == 0) begin
            if (h[9:0] == 0) ld_cvt = {h[15], 31'd0};
            else begin s = 0; for (k = 0; k < 10; k = k + 1) if (h[k]) s = 9 - k;   // leading one (bounded loop, 20m)
              ld_cvt = {h[15], 8'd112 - s[7:0], (h[9:0] << (s + 1)) & 10'h3FF, 13'd0}; end
          end else if (h[14:10] == 31) ld_cvt = {h[15], 8'hFF, h[9:0], 13'd0};
          else ld_cvt = {h[15], {3'd0, h[14:10]} + 8'd112, h[9:0], 13'd0};
        end
        4'd3: begin b8 = raw[7:0];                                  // FP8 E4M3
          if (b8[6:3] == 0) ld_cvt = (b8[2:0] == 0) ? {b8[7], 31'd0} :
            (b8[2] ? {b8[7], 8'd120, b8[1:0], 21'd0} : b8[1] ? {b8[7], 8'd119, b8[0], 22'd0} : {b8[7], 8'd118, 23'd0});
          else if (b8[6:0] == 7'h7F) ld_cvt = 32'h7FC00000;
          else ld_cvt = {b8[7], {4'd0, b8[6:3]} + 8'd120, b8[2:0], 20'd0};
        end
        4'd4: begin b8 = raw[7:0];                                  // FP8 E5M2
          if (b8[6:2] == 0) ld_cvt = (b8[1:0] == 0) ? {b8[7], 31'd0} :
            (b8[1] ? {b8[7], 8'd112, b8[0], 22'd0} : {b8[7], 8'd111, 23'd0});
          else ld_cvt = {b8[7], {3'd0, b8[6:2]} + 8'd112, b8[1:0], 21'd0};
        end
        4'd7: begin b8 = raw[7:0];                                  // INT8, exact
          s = $signed(b8);
          if (s == 0) ld_cvt = 0;
          else begin : i8
            reg [7:0] mg; integer p, k;
            mg = b8[7] ? -b8 : b8; p = 0; for (k = 0; k < 8; k = k + 1) if (mg[k]) p = k;
            ld_cvt = {b8[7], 8'd127 + p[7:0], sh23(mg, 23 - p)};
          end
        end
        default: ld_cvt = 32'd0;
      endcase
    end
  endfunction
  assign y = ld_cvt(dt, raw);
endmodule

// one lane: elementwise operations (funct7 of custom-1 funct3 0)
module xcry_vlane (input [6:0] fn, input [31:0] a, input [31:0] b, input [31:0] c, input [31:0] m, output reg [31:0] y);
  wire [31:0] nb = {~b[31], b[30:0]};
  wire [31:0] s_add, s_sub, p, fma;
  xcry_fadd_rn ad (.a(a), .b(b), .y(s_add));
  xcry_fadd_rn sb (.a(a), .b(nb), .y(s_sub));
  xcry_fmul_rn mu (.a(a), .b(b), .y(p));
  xcry_fadd_rn fa (.a(c), .b(p), .y(fma));
  // transcendentals
  wire [31:0] x2, x3, c3, s3, u, nu, eu, den, rd, ya, rc, rs;
  xcry_fmul_rn g1 (.a(a), .b(a), .y(x2));
  xcry_fmul_rn g2 (.a(x2), .b(a), .y(x3));
  xcry_fmul_rn g3 (.a(x3), .b(32'h3D372713), .y(c3));              // 0.044715
  xcry_fadd_rn g4 (.a(a), .b(c3), .y(s3));
  xcry_fmul_rn g5 (.a(s3), .b(32'h3FCC422A), .y(u));               // 2 * 0.7978845608
  assign nu = fn == 7'd16 ? a : fn == 7'd20 ? {~u[31], u[30:0]} : {~a[31], a[30:0]};
  xcry_exp e1 (.x(nu), .y(eu));
  xcry_fadd_rn g6 (.a(32'h3F800000), .b(eu), .y(den));
  xcry_recip g7 (.x(fn == 7'd18 ? a : den), .y(rd));
  xcry_fmul_rn g8 (.a(a), .b(rd), .y(ya));
  xcry_rsqrt rq (.x(a), .y(rs));
  wire big = !nu[31] && nu[30:0] >= 31'h42B00000;
  // FP8 E4M3 low part (VQRES)
  wire [31:0] hq, hv, lo;
  xcry_cvt cv (.x(a), .dt(2'd2), .q(hq), .v(hv));
  xcry_fadd_rn qr (.a(a), .b({~hv[31], hv[30:0]}), .y(lo));
  wire lt = (a[31] != b[31]) ? (a[31] && (a[30:0] != 0 || b[30:0] != 0)) : (a[31] ? a[30:0] > b[30:0] : a[30:0] < b[30:0]);
  wire nab = (a[30:23] == 8'hFF && a[22:0] != 0) || (b[30:23] == 8'hFF && b[22:0] != 0);   // IEEE: NaN compares false
  wire eq = !nab && (a == b || (a[30:0] == 0 && b[30:0] == 0));
  always @* case (fn)
    7'd0, 7'd8: y = s_add;
    7'd1, 7'd9: y = s_sub;
    7'd2, 7'd10: y = p;
    7'd3, 7'd11: y = fma;
    7'd4: y = lt ? b : a;
    7'd5: y = lt ? a : b;
    7'd6: y = {1'b0, a[30:0]};                                     // 0.4.1: VABS
    7'd16: y = eu;
    7'd17: y = rs;
    7'd18: y = rd;
    7'd19, 7'd20: y = big ? {a[31], 31'd0} : ya;
    7'd21: y = (lt && !nab) ? 32'h3F800000 : 32'd0;
    7'd22: y = eq ? 32'h3F800000 : 32'd0;
    7'd23: y = (m[30:0] != 0) ? a : b;
    7'd24: y = lo;
    default: y = 32'd0;
  endcase
endmodule

module xcry_vpu #(parameter L = 64) (
  input clk, input rst,
  input op_valid, input op_f3, input [6:0] op_f7, input [4:0] op_rd, input [4:0] op_rs1, input [4:0] op_rs2,
  input [31:0] xs1, input [31:0] xs2, input [31:0] fs1, input [127:0] td,
  output reg done, output reg wx, output reg wf, output reg [31:0] res, output reg trap_v, output reg [7:0] trap_code,
  output reg [1:0] m_req, output reg [1:0] m_we, output reg [63:0] m_addr, output reg [1023:0] m_wdata,
  output reg [127:0] m_wbe, input [1:0] m_gnt, input [1:0] m_rvalid, input [1023:0] m_rdata,
  output reg [6:0] vl, output reg [63:0] busy_cycles
);
  reg [L*32-1:0] V [0:31];
  // ---------------- elementwise lanes
  reg [6:0] f7; reg [4:0] rd, rs1, rs2; reg [31:0] x1, x2, f1; reg [127:0] D; reg f3;
  wire [L*32-1:0] lane_y;
  genvar g;
  generate for (g = 0; g < L; g = g + 1) begin : ln
    wire [31:0] bb = (f7 >= 7'd8 && f7 <= 7'd11) ? f1 : V[rs2][g*32 +: 32];
    xcry_vlane u (.fn(f7), .a(V[rs1][g*32 +: 32]), .b(bb), .c(V[rd][g*32 +: 32]), .m(V[0][g*32 +: 32]), .y(lane_y[g*32 +: 32]));
  end endgenerate
  // ---------------- reductions
  function automatic flt(input [31:0] a, input [31:0] b);
    flt = (a[31] != b[31]) ? (a[31] && (a[30:0] != 0 || b[30:0] != 0)) : (a[31] ? a[30:0] > b[30:0] : a[30:0] < b[30:0]);
  endfunction
  reg [31:0] rmax; reg [6:0] amax_i; integer ri;
  always @* begin
    rmax = V[rs1][31:0]; amax_i = 0;
    for (ri = 1; ri < L; ri = ri + 1)
      if (ri < vl && flt(rmax, V[rs1][ri*32 +: 32])) begin rmax = V[rs1][ri*32 +: 32]; amax_i = ri; end
  end
  // VREDSUM in numpy's pairwise order (float32): n < 8 sequential from +0; else 8 strided partial sums of the
  // first n - n % 8 elements, ((r0 + r1) + (r2 + r3)) + ((r4 + r5) + (r6 + r7)), then the rest one by one
  wire [31:0] ps [0:8][0:7];                 // ps[k][j] = partial j after k blocks of 8
  wire [31:0] sq [0:L];                       // sequential sum (n < 8) / tail
  genvar j, k;
  generate for (j = 0; j < 8; j = j + 1) begin : pj
    assign ps[1][j] = V[rs1][j*32 +: 32];
    for (k = 1; k < 8; k = k + 1) begin : pk
      wire [31:0] s;
      xcry_fadd_rn a (.a(ps[k][j]), .b(V[rs1][(k*8+j)*32 +: 32]), .y(s));
      assign ps[k+1][j] = (k < vl / 8) ? s : ps[k][j];
    end
  end endgenerate
  wire [31:0] t01, t23, t45, t67, t0123, t4567, tree;
  xcry_fadd_rn r01 (.a(ps[8][0]), .b(ps[8][1]), .y(t01));
  xcry_fadd_rn r23 (.a(ps[8][2]), .b(ps[8][3]), .y(t23));
  xcry_fadd_rn r45 (.a(ps[8][4]), .b(ps[8][5]), .y(t45));
  xcry_fadd_rn r67 (.a(ps[8][6]), .b(ps[8][7]), .y(t67));
  xcry_fadd_rn r03 (.a(t01), .b(t23), .y(t0123));
  xcry_fadd_rn r47 (.a(t45), .b(t67), .y(t4567));
  xcry_fadd_rn r07 (.a(t0123), .b(t4567), .y(tree));
  assign sq[0] = (vl < 8) ? 32'd0 : tree;
  generate for (j = 0; j < L; j = j + 1) begin : tl
    wire [31:0] s;
    xcry_fadd_rn a (.a(sq[j]), .b(V[rs1][j*32 +: 32]), .y(s));
    wire use_ = (vl < 8) ? (j < vl) : (j >= vl - vl % 8 && j < vl);
    assign sq[j+1] = use_ ? s : sq[j];
  end endgenerate
  wire [31:0] rsum = sq[L];

  // ---------------- element addresses (VLD / VST): idx = x[rs2] + i
  function [3:0] eb_of(input [3:0] dt);
    case (dt) 4'd0, 4'd8: eb_of = 4; 4'd1, 4'd2: eb_of = 2; default: eb_of = 1; endcase
  endfunction
  wire [3:0] eb = eb_of(D[99:96]);
  wire [15:0] dcols = D[71:56]; wire [23:0] dstr = D[95:72]; wire dT = D[100];
  reg [31:0] r0, c0; reg [31:0] ea [0:L-1]; integer ai; reg [31:0] rr, cc;
  always @* begin
    r0 = (dcols == 0) ? 0 : x2 / dcols; c0 = (dcols == 0) ? 0 : x2 % dcols;
    rr = r0; cc = c0;
    for (ai = 0; ai < L; ai = ai + 1) begin
      ea[ai] = D[31:0] + (dT ? cc * dstr + rr * eb : rr * dstr + cc * eb);
      cc = cc + 1; if (cc == dcols) begin cc = 0; rr = rr + 1; end
    end
  end
  function [22:0] sh23(input [31:0] v, input integer n);
    reg [31:0] t; begin t = v << n; sh23 = t[22:0]; end
  endfunction
  // FP32 value of an element from its bytes
  function [31:0] ld_cvt(input [3:0] dt, input [31:0] raw);
    reg [7:0] b8; reg [15:0] h; integer s, k;
    begin
      case (dt)
        4'd0: ld_cvt = raw;
        4'd1: ld_cvt = {raw[15:0], 16'd0};
        4'd2: begin h = raw[15:0];                                  // FP16 (subnormals exact)
          if (h[14:10] == 0) begin
            if (h[9:0] == 0) ld_cvt = {h[15], 31'd0};
            else begin s = 0; for (k = 0; k < 10; k = k + 1) if (h[k]) s = 9 - k;   // leading one (bounded loop, 20m)
              ld_cvt = {h[15], 8'd112 - s[7:0], (h[9:0] << (s + 1)) & 10'h3FF, 13'd0}; end
          end else if (h[14:10] == 31) ld_cvt = {h[15], 8'hFF, h[9:0], 13'd0};
          else ld_cvt = {h[15], {3'd0, h[14:10]} + 8'd112, h[9:0], 13'd0};
        end
        4'd3: begin b8 = raw[7:0];                                  // FP8 E4M3
          if (b8[6:3] == 0) ld_cvt = (b8[2:0] == 0) ? {b8[7], 31'd0} :
            (b8[2] ? {b8[7], 8'd120, b8[1:0], 21'd0} : b8[1] ? {b8[7], 8'd119, b8[0], 22'd0} : {b8[7], 8'd118, 23'd0});
          else if (b8[6:0] == 7'h7F) ld_cvt = 32'h7FC00000;
          else ld_cvt = {b8[7], {4'd0, b8[6:3]} + 8'd120, b8[2:0], 20'd0};
        end
        4'd4: begin b8 = raw[7:0];                                  // FP8 E5M2
          if (b8[6:2] == 0) ld_cvt = (b8[1:0] == 0) ? {b8[7], 31'd0} :
            (b8[1] ? {b8[7], 8'd112, b8[0], 22'd0} : {b8[7], 8'd111, 23'd0});
          else ld_cvt = {b8[7], {3'd0, b8[6:2]} + 8'd112, b8[1:0], 21'd0};
        end
        4'd7: begin b8 = raw[7:0];                                  // INT8, exact
          s = $signed(b8);
          if (s == 0) ld_cvt = 0;
          else begin : i8
            reg [7:0] mg; integer p, k;
            mg = b8[7] ? -b8 : b8; p = 0; for (k = 0; k < 8; k = k + 1) if (mg[k]) p = k;
            ld_cvt = {b8[7], 8'd127 + p[7:0], sh23(mg, 23 - p)};
          end
        end
        default: ld_cvt = 32'd0;
      endcase
    end
  endfunction
  // store conversion (RNE, saturating as xcrysim fp.quantize): FP32, BF16, FP8 E4M3
  wire [L*32-1:0] st_q;
  generate for (g = 0; g < L; g = g + 1) begin : sc
    wire [31:0] x = V[rd][g*32 +: 32];
    wire [31:0] xb = (x[30:0] > 31'h7F7F0000 && x[30:23] != 8'hFF) ? {x[31], 31'h7F7F0000} : x;   // clip to BF16 max
    wire [31:0] q, v;
    xcry_cvt cv (.x(D[99:96] == 4'd1 ? xb : x), .dt(D[99:96] == 4'd1 ? 2'd1 : D[99:96] == 4'd3 ? 2'd2 : 2'd0), .q(q), .v(v));
    assign st_q[g*32 +: 32] = q;
  end endgenerate

  // ---------------- rev E (task 85): VCMPRS compaction and VHIST bins
  wire is_cmp = f3 && f7 == 7'd11;
  reg [31:0] cbase;                           // VCMPRS: x[rs2], the index of lane 0
  reg [L-1:0] cmask; reg [7:0] cn; reg [6:0] clane [0:L-1]; integer ci;
  always @* begin                             // lanes with v0 != 0 (-0.0 counts as zero, NaN as set), in order
    cn = 0;
    for (ci = 0; ci < L; ci = ci + 1) begin
      clane[ci] = 0;
      cmask[ci] = (ci < vl) && (V[0][ci*32 +: 31] != 0);
    end
    for (ci = 0; ci < L; ci = ci + 1)
      if (cmask[ci]) begin clane[cn[5:0]] = ci; cn = cn + 1; end
  end
  reg [L*32-1:0] cdata; integer cj;
  always @* for (cj = 0; cj < L; cj = cj + 1) cdata[cj*32 +: 32] = cbase + clane[cj];
  wire [L*32-1:0] st_w = is_cmp ? cdata : st_q;
  // VHIST: HL lanes a cycle, b = clamp(floor((x - f[rs2]) * f[rs2+1]), 0, 63), both steps rounded to FP32
  localparam HL = 8;
  reg [3:0] hb; reg [6:0] hcnt [0:63];
  wire [31:0] hsc = x2;                       // f[rs2+1] (the core passes it in xs2)
  wire [6:0] hbin [0:HL-1]; wire [HL-1:0] hval;
  generate for (g = 0; g < HL; g = g + 1) begin : hl
    wire [31:0] x = V[rs1][(hb[2:0]*HL+g)*32 +: 32];
    wire [31:0] d, t;
    xcry_fadd_rn s (.a(x), .b({~f1[31], f1[30:0]}), .y(d));
    xcry_fmul_rn m (.a(d), .b(hsc), .y(t));
    // NaN as IEEE gives it (the fp32 helpers do not carry NaN through): x or the offset NaN, inf - inf,
    // a NaN scale, inf * 0
    wire xn = x[30:23] == 8'hFF && x[22:0] != 0, on = f1[30:23] == 8'hFF && f1[22:0] != 0;
    wire sn = hsc[30:23] == 8'hFF && hsc[22:0] != 0;
    wire xi = x[30:0] == 31'h7F800000, oi = f1[30:0] == 31'h7F800000, si = hsc[30:0] == 31'h7F800000;
    wire dn = xn || on || (xi && oi && x[31] == f1[31]);
    wire di = !dn && (xi || oi || d[30:23] == 8'hFF), dz = d[30:0] == 0;
    wire nan = dn || sn || (di && hsc[30:0] == 0) || (dz && !di && si);
    wire [7:0] e = t[30:23];
    wire [5:0] fl = (e < 8'd127) ? 6'd0 : ({1'b1, t[22:0]} >> (8'd150 - e));
    assign hbin[g] = (t[31] || t[30:0] == 0) ? 7'd0 : (e >= 8'd133) ? 7'd63 : {1'b0, fl};
    assign hval[g] = !nan && (hb[2:0]*HL + g) < vl;
  end endgenerate
  reg [64*7-1:0] hnext; integer hh;             // counts after this cycle's HL lanes
  always @* begin
    for (hh = 0; hh < 64; hh = hh + 1) hnext[hh*7 +: 7] = hcnt[hh];
    for (hh = 0; hh < HL; hh = hh + 1) if (hval[hh]) hnext[hbin[hh]*7 +: 7] = hnext[hbin[hh]*7 +: 7] + 7'd1;
  end
  // second phase: HL bins a cycle, v[rd][b] += count (one FP32 addition of the exact count; same as count
  // additions of 1.0 while the bin stays below 2^24)
  wire [31:0] hsum [0:HL-1];
  generate for (g = 0; g < HL; g = g + 1) begin : ha
    xcry_fadd_rn a (.a(V[rd][(hb[2:0]*HL+g)*32 +: 32]), .b(i2f({25'd0, hcnt[hb[2:0]*HL+g]})), .y(hsum[g]));
  end endgenerate

  // ---------------- VQUANT.NV4 (one block of 16 lanes per cycle)
  reg [2:0] qb;                               // block
  reg [31:0] qam; integer qi;
  always @* begin
    qam = 0;
    for (qi = 0; qi < 16; qi = qi + 1)
      if ({1'b0, V[rd][(qb*16+qi)*32 +: 31]} > {1'b0, qam[30:0]}) qam = {1'b0, V[rd][(qb*16+qi)*32 +: 31]};
  end
  wire [31:0] qs32, qsq, qsv;
  xcry_fdiv_rn qd (.a(qam), .b(32'h40C00000), .y(qs32));            // amax / 6
  xcry_cvt qc (.x(qs32), .dt(2'd2), .q(qsq), .v(qsv));
  wire [31:0] qdiv = (qsv[30:0] == 0) ? 32'h3F800000 : qsv;
  wire [63:0] qcodes;
  generate for (g = 0; g < 16; g = g + 1) begin : qe
    wire [31:0] x = V[rd][(qb*16+g)*32 +: 32];
    wire [31:0] q;
    xcry_fdiv_rn d (.a(x), .b(qdiv), .y(q));
    wire [30:0] a = q[30:0];
    wire [2:0] c = (a < 31'h3E800000) ? 3'd0 : (a == 31'h3E800000) ? 3'd0 : (a < 31'h3F400000) ? 3'd1 :
                   (a <= 31'h3FA00000) ? 3'd2 : (a < 31'h3FE00000) ? 3'd3 : (a <= 31'h40200000) ? 3'd4 :
                   (a < 31'h40600000) ? 3'd5 : (a <= 31'h40A00000) ? 3'd6 : 3'd7;
    assign qcodes[g*4 +: 4] = {q[31], c};
  end endgenerate
  wire [31:0] qidx = x2 + qb * 16;
  wire [31:0] qr = qidx / dcols, qcc = qidx % dcols;
  wire [31:0] qea = D[31:0] + qr * dstr + qcc / 2;
  wire [31:0] qsa = D[31:0] + {{8{D[127]}}, D[127:104]} + (qr * dcols + qcc) / 16;

  // ---------------- VTOPK: candidates (16 old + vl new), 16 selection steps
  reg [31:0] tv [0:79]; reg [31:0] ti [0:79]; reg [79:0] tu; reg [4:0] tk;
  reg [6:0] tbest; integer tj;
  always @* begin
    tbest = 0;
    for (tj = 0; tj < 80; tj = tj + 1)
      if (!tu[tj] && (tu[tbest] || flt(tv[tbest], tv[tj]) || (tv[tj] == tv[tbest] && ti[tj] < ti[tbest]))) tbest = tj;
  end
  function [31:0] i2f(input [31:0] v);        // exact for v < 2^24
    integer p, k; begin
      if (v == 0) i2f = 0;
      else begin p = 0; for (k = 0; k < 32; k = k + 1) if (v[k]) p = k; i2f = {1'b0, 8'd127 + p[7:0], sh23(v, 23 - p)}; end
    end
  endfunction
  function [31:0] f2i(input [31:0] f);
    begin f2i = (f[30:23] < 127) ? 0 : ({1'b1, f[22:0]} >> (150 - f[30:23])); end
  endfunction

  // ---------------- control
  localparam S_IDLE = 0, S_EXEC = 1, S_MEM = 2, S_QNT = 3, S_TOPK = 4, S_HIST = 5, S_HADD = 6;
  reg [2:0] st; reg [63:0] pend, infl;       // lanes still to load / store; lanes whose line read is in flight
  reg [1:0] ogr; reg [31:0] oline [0:1];
  integer i, p;
  reg [31:0] L1, L2; reg h1, h2; reg [63:0] m1, m2;
  wire [63:0] pend2 = pend & ~infl;
  always @* begin                             // the next two distinct lines with lanes to do
    h1 = 0; h2 = 0; L1 = 0; L2 = 0; m1 = 0; m2 = 0;
    for (p = 0; p < L; p = p + 1)
      if (pend2[p]) begin
        if (!h1) begin h1 = 1; L1 = ea[p] >> 6; end
        else if (!h2 && (ea[p] >> 6) != L1) begin h2 = 1; L2 = ea[p] >> 6; end
      end
    for (p = 0; p < L; p = p + 1) begin
      if (pend2[p] && h1 && (ea[p] >> 6) == L1) m1[p] = 1'b1;
      if (pend2[p] && h2 && (ea[p] >> 6) == L2) m2[p] = 1'b1;
    end
  end
  reg [511:0] wl [0:1]; reg [63:0] wm [0:1]; integer wi; reg [5:0] bo;
  always @* begin                             // VST: merged line data and byte masks of the two lines
    for (wi = 0; wi < 2; wi = wi + 1) begin wl[wi] = 0; wm[wi] = 0; end
    for (p = 0; p < L; p = p + 1) begin
      bo = ea[p][5:0];
      if (m1[p]) begin
        for (wi = 0; wi < 4; wi = wi + 1) if (wi < eb) begin wl[0][(bo + wi) * 8 +: 8] = st_w[p*32 + wi*8 +: 8]; wm[0][bo + wi] = 1'b1; end
      end else if (m2[p]) begin
        for (wi = 0; wi < 4; wi = wi + 1) if (wi < eb) begin wl[1][(bo + wi) * 8 +: 8] = st_w[p*32 + wi*8 +: 8]; wm[1][bo + wi] = 1'b1; end
      end
    end
  end
  wire is_st = f3 && (f7 == 7'd1 || f7 == 7'd11);     // VST, rev E VCMPRS
  always @* begin
    m_req = 0; m_we = 0; m_addr = 0; m_wdata = 0; m_wbe = 0;
    if (st == S_MEM) begin
      if (h1) begin m_req[0] = 1; m_we[0] = is_st; m_addr[31:0] = L1; m_wdata[511:0] = wl[0]; m_wbe[63:0] = wm[0]; end
      if (h2) begin m_req[1] = 1; m_we[1] = is_st; m_addr[63:32] = L2; m_wdata[1023:512] = wl[1]; m_wbe[127:64] = wm[1]; end
    end
    if (st == S_QNT) begin
      m_req = ~ogr; m_we = 2'b11; m_addr[31:0] = qea >> 6; m_addr[63:32] = qsa >> 6;
      m_wdata[511:0] = {448'd0, qcodes} << (qea[5:0] * 8); m_wbe[63:0] = 64'hFF << qea[5:0];
      m_wdata[1023:512] = {504'd0, qsq[7:0]} << (qsa[5:0] * 8); m_wbe[127:64] = 64'h1 << qsa[5:0];
    end
  end
  // lanes finished this cycle: stores at the grant, loads when the line arrives
  reg [63:0] clr; reg [63:0] lmask [0:1];
  always @* begin
    clr = 0;
    for (p = 0; p < L; p = p + 1) begin
      lmask[0][p] = infl[p] && (ea[p] >> 6) == oline[0];
      lmask[1][p] = infl[p] && (ea[p] >> 6) == oline[1];
    end
    if (is_st) clr = (m_gnt[0] ? m1 : 64'd0) | (m_gnt[1] ? m2 : 64'd0);
    else clr = (m_rvalid[0] ? lmask[0] : 64'd0) | (m_rvalid[1] ? lmask[1] : 64'd0);
  end
  wire [3:0] dt = D[99:96];
  reg [L*32-1:0] ldrow; integer lp;               // VLD: lanes returned this cycle merged into V[rd]
  always @* begin
    ldrow = V[rd];
    for (lp = 0; lp < L; lp = lp + 1)
      if (clr[lp]) ldrow[lp*32 +: 32] = ld_cvt(dt, m_rdata[(lmask[0][lp] && m_rvalid[0] ? 0 : 512) + ea[lp][5:0] * 8 +: 32]);
  end
  always @(posedge clk) begin
    done <= 1'b0; wx <= 1'b0; wf <= 1'b0; trap_v <= 1'b0;
    if (rst) begin st <= S_IDLE; vl <= 7'd64; busy_cycles <= 0; for (i = 0; i < 32; i = i + 1) V[i] <= 0; end
    else begin
      if (st != S_IDLE) busy_cycles <= busy_cycles + 1;
      case (st)
        S_IDLE: if (op_valid) begin
          f3 <= op_f3; f7 <= op_f7; rd <= op_rd; rs1 <= op_rs1; rs2 <= op_rs2; x1 <= xs1; x2 <= xs2; f1 <= fs1; D <= td;
          st <= S_EXEC;
        end
        S_EXEC: begin
          st <= S_IDLE; done <= 1'b1;
          if (!f3) begin                                          // 0.4.1: unknown funct7 traps ILLEGAL (P6)
            if (f7 <= 7'd6 || (f7 >= 7'd8 && f7 <= 7'd11) || (f7 >= 7'd16 && f7 <= 7'd24)) V[rd] <= lane_y;
            else begin trap_v <= 1'b1; trap_code <= 8'h01; end
          end
          else case (f7)
            7'd0, 7'd1: begin                                    // VLD / VST
              if (!(dt == 0 || dt == 1 || dt == 3 || (!is_st && (dt == 2 || dt == 4 || dt == 7)))) begin
                trap_v <= 1'b1; trap_code <= 8'h05;
              end else begin
                st <= S_MEM; done <= 1'b0; infl <= 0;
                for (i = 0; i < L; i = i + 1) pend[i] <= i < vl;
              end
            end
            7'd2: begin res <= rmax; wf <= 1'b1; end
            7'd3: begin res <= rsum; wf <= 1'b1; end
            7'd4: for (i = 0; i < L; i = i + 1) V[rd][i*32 +: 32] <= f1;
            7'd5: begin
              if (dt != 4'd6 || D[100] || x2 % 16 != 0 || vl % 16 != 0) begin trap_v <= 1'b1; trap_code <= 8'h05; end
              else if (vl != 0) begin st <= S_QNT; done <= 1'b0; qb <= 0; ogr <= 0; end
            end
            7'd6: begin vl <= (x1 > 64) ? 7'd64 : x1[6:0]; res <= (x1 > 64) ? 32'd64 : x1; wx <= 1'b1; end
            7'd7: begin res <= {25'd0, amax_i}; wx <= 1'b1; end
            7'd8: begin
              if (rd > 30) begin trap_v <= 1'b1; trap_code <= 8'h05; end
              else begin
                st <= S_TOPK; done <= 1'b0; tk <= 0;
                for (i = 0; i < 16; i = i + 1) begin
                  tv[i] <= V[rd][i*32 +: 32]; ti[i] <= f2i(V[rd+1][i*32 +: 32]); tu[i] <= 1'b0;
                end
                for (i = 16; i < 80; i = i + 1) begin
                  tv[i] <= V[rs1][(i-16)*32 +: 32]; ti[i] <= x2 + i - 16; tu[i] <= (i - 16) >= vl;
                end
              end
            end
            7'd10: begin                                         // VHIST (rev E)
              if (rs2 > 30) begin trap_v <= 1'b1; trap_code <= 8'h01; end
              else begin st <= S_HIST; done <= 1'b0; hb <= 0; for (i = 0; i < 64; i = i + 1) hcnt[i] <= 0; end
            end
            7'd11: begin                                         // VCMPRS (rev E): x[rd] in xs1, x[rs2] in xs2
              if (dt != 4'd8) begin trap_v <= 1'b1; trap_code <= 8'h05; end
              else if ({8'd0, x1} + cn > D[55:40] * D[71:56]) begin trap_v <= 1'b1; trap_code <= 8'h02; end
              else if (cn == 0) begin res <= x1; wx <= 1'b1; end
              else begin
                st <= S_MEM; done <= 1'b0; infl <= 0; x2 <= x1; cbase <= x2; res <= x1 + cn;
                for (i = 0; i < L; i = i + 1) pend[i] <= i < cn;
              end
            end
            default: begin trap_v <= 1'b1; trap_code <= 8'h01; end
          endcase
        end
        S_HIST: begin
          for (i = 0; i < 64; i = i + 1) hcnt[i] <= hnext[i*7 +: 7];
          hb <= hb + 1;
          if (hb == 7) begin hb <= 0; st <= S_HADD; end
        end
        S_HADD: begin
          for (i = 0; i < HL; i = i + 1)
            if (hcnt[hb[2:0]*HL+i] != 0) V[rd][(hb[2:0]*HL+i)*32 +: 32] <= hsum[i];
          hb <= hb + 1;
          if (hb == 7) begin st <= S_IDLE; done <= 1'b1; end
        end
        S_MEM: begin
          if (m_gnt[0]) oline[0] <= L1;
          if (m_gnt[1]) oline[1] <= L2;
          if (!is_st) begin
            V[rd] <= ldrow;
            infl <= (infl & ~clr) | (m_gnt[0] ? m1 : 64'd0) | (m_gnt[1] ? m2 : 64'd0);
          end
          pend <= pend & ~clr;
          if ((pend & ~clr) == 0) begin st <= S_IDLE; done <= 1'b1; if (is_cmp) wx <= 1'b1; end
        end
        S_QNT: begin
          ogr <= ogr | m_gnt;
          if ((ogr | m_gnt) == 2'b11) begin
            ogr <= 0;
            if ((qb + 1) * 16 >= vl) begin st <= S_IDLE; done <= 1'b1; end else qb <= qb + 1;
          end
        end
        S_TOPK: begin
          tu[tbest] <= 1'b1;
          V[rd][tk*32 +: 32] <= tv[tbest]; V[rd+1][tk*32 +: 32] <= i2f(ti[tbest]);
          tk <= tk + 1;
          if (tk == 15) begin st <= S_IDLE; done <= 1'b1; end
        end
        default: st <= S_IDLE;
      endcase
    end
  end
endmodule
