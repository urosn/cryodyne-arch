// Xcry 0.3.6 RTL (task 20a): drain epilogue of MX.ST, one accumulator row of N FP32 values per call.
// Order as in xcrysim MX.ST: Y = acc * scale; + bias; * colscale; causal mask; rowop (1 online softmax,
// 2 normalise by l, 3 row scale); act (0 none, 1 SiLU, 2 GELU tanh form, 3 ReLU); resid (store Y - fp8/bf16(Y));
// convert to the output type (0 FP32, 1 BF16, 2 FP8 E4M3, saturating at 448) with round to nearest even.
// FP32 multiply and add round to nearest even, so scale / bias / colscale / row scale / ReLU / resid match
// xcrysim bit for bit; exp (64-entry 2^x table, linear interpolation, ~2e-5) and 1/x (64-entry seed, two Newton
// steps) are approximations, so softmax, NORM, SiLU and GELU match to a tolerance. Subnormal FP32 results flush to 0.
// Prototype: the row is combinational with one output register; the product pipelines it (mx_drain_latency).
module xcry_fmul_rn (input [31:0] a, input [31:0] b, output reg [31:0] y);
  reg [47:0] p; reg signed [10:0] e; reg [23:0] m; reg g, st;
  always @* begin
    p = 0; e = 0; m = 0; g = 0; st = 0;   // temporaries: no latch (20m lint)
    if (a[30:23] == 0 || b[30:23] == 0) y = {a[31] ^ b[31], 31'd0};
    else begin
      p = {1'b1, a[22:0]} * {1'b1, b[22:0]};
      e = $signed({3'b0, a[30:23]}) + $signed({3'b0, b[30:23]}) - 11'sd127;
      if (p[47]) begin m = p[47:24]; g = p[23]; st = |p[22:0]; e = e + 1; end
      else begin m = p[46:23]; g = p[22]; st = |p[21:0]; end
      if (g && (st || m[0])) begin
        if (m == 24'hFFFFFF) begin m = 24'h800000; e = e + 1; end else m = m + 1;
      end
      if (e <= 0) y = {a[31] ^ b[31], 31'd0};
      else if (e >= 255) y = {a[31] ^ b[31], 8'hFF, 23'd0};
      else y = {a[31] ^ b[31], e[7:0], m[22:0]};
    end
  end
endmodule

module xcry_fadd_rn (input [31:0] a, input [31:0] b, output reg [31:0] y);
  reg [31:0] x, z; reg [26:0] mx, mz, sh; reg [27:0] s; reg [8:0] d; reg signed [10:0] e; integer i, msb;
  reg [23:0] m; reg g, rs;
  always @* begin
    x = 0; z = 0; mx = 0; mz = 0; sh = 0; s = 0; d = 0; e = 0; m = 0; g = 0; rs = 0; msb = 0;   // temporaries: no latch (20m lint)
    if (a[30:23] == 0) y = (b[30:23] == 0) ? 32'd0 : b;
    else if (b[30:23] == 0) y = a;
    else begin
      if (a[30:0] >= b[30:0]) begin x = a; z = b; end else begin x = b; z = a; end
      d = x[30:23] - z[30:23];
      mx = {1'b1, x[22:0], 3'b0};
      mz = {1'b1, z[22:0], 3'b0};
      if (d >= 27) mz = 27'd1;                                   // only sticky left
      else if (d != 0) begin
        sh = mz >> d;
        mz = sh | ((mz & ((27'd1 << d) - 1)) != 0);
      end
      s = (x[31] == z[31]) ? {1'b0, mx} + {1'b0, mz} : {1'b0, mx} - {1'b0, mz};
      e = {3'b0, x[30:23]};
      msb = -1;
      for (i = 0; i < 28; i = i + 1) if (s[i]) msb = i;
      if (msb < 0) y = 32'd0;
      else begin
        if (msb == 27) begin s = (s >> 1) | s[0]; e = e + 1; end
        else if (msb < 26) begin s = s << (26 - msb); e = e - (26 - msb); end
        m = s[26:3]; g = s[2]; rs = |s[1:0];
        if (g && (rs || m[0])) begin
          if (m == 24'hFFFFFF) begin m = 24'h800000; e = e + 1; end else m = m + 1;
        end
        if (e <= 0) y = 32'd0;
        else if (e >= 255) y = {x[31], 8'hFF, 23'd0};
        else y = {x[31], e[7:0], m[22:0]};
      end
    end
  end
endmodule

// a > b for FP32 (no NaN); -inf = 0xFF800000 works as a large negative number
function automatic fgt(input [31:0] a, input [31:0] b);
  if (a[31] != b[31]) fgt = !a[31] && (a[30:0] != 0 || b[30:0] != 0);
  else if (!a[31]) fgt = a[30:0] > b[30:0];
  else fgt = a[30:0] < b[30:0];
endfunction

module xcry_exp (input [31:0] x, output reg [31:0] y);
  wire [31:0] t;
  xcry_fmul_rn mu (.a(x), .b(32'h3FB8AA3B), .y(t));            // x * log2(e)
  function [24:0] exp2_lut(input [6:0] k);
    case (k)
      7'd0: exp2_lut = 25'd8388608;
      7'd1: exp2_lut = 25'd8479954;
      7'd2: exp2_lut = 25'd8572295;
      7'd3: exp2_lut = 25'd8665641;
      7'd4: exp2_lut = 25'd8760003;
      7'd5: exp2_lut = 25'd8855394;
      7'd6: exp2_lut = 25'd8951823;
      7'd7: exp2_lut = 25'd9049301;
      7'd8: exp2_lut = 25'd9147842;
      7'd9: exp2_lut = 25'd9247455;
      7'd10: exp2_lut = 25'd9348154;
      7'd11: exp2_lut = 25'd9449948;
      7'd12: exp2_lut = 25'd9552851;
      7'd13: exp2_lut = 25'd9656875;
      7'd14: exp2_lut = 25'd9762032;
      7'd15: exp2_lut = 25'd9868333;
      7'd16: exp2_lut = 25'd9975792;
      7'd17: exp2_lut = 25'd10084422;
      7'd18: exp2_lut = 25'd10194234;
      7'd19: exp2_lut = 25'd10305242;
      7'd20: exp2_lut = 25'd10417458;
      7'd21: exp2_lut = 25'd10530897;
      7'd22: exp2_lut = 25'd10645571;
      7'd23: exp2_lut = 25'd10761494;
      7'd24: exp2_lut = 25'd10878679;
      7'd25: exp2_lut = 25'd10997140;
      7'd26: exp2_lut = 25'd11116891;
      7'd27: exp2_lut = 25'd11237946;
      7'd28: exp2_lut = 25'd11360319;
      7'd29: exp2_lut = 25'd11484025;
      7'd30: exp2_lut = 25'd11609078;
      7'd31: exp2_lut = 25'd11735492;
      7'd32: exp2_lut = 25'd11863283;
      7'd33: exp2_lut = 25'd11992466;
      7'd34: exp2_lut = 25'd12123055;
      7'd35: exp2_lut = 25'd12255067;
      7'd36: exp2_lut = 25'd12388516;
      7'd37: exp2_lut = 25'd12523418;
      7'd38: exp2_lut = 25'd12659789;
      7'd39: exp2_lut = 25'd12797645;
      7'd40: exp2_lut = 25'd12937002;
      7'd41: exp2_lut = 25'd13077877;
      7'd42: exp2_lut = 25'd13220286;
      7'd43: exp2_lut = 25'd13364245;
      7'd44: exp2_lut = 25'd13509772;
      7'd45: exp2_lut = 25'd13656884;
      7'd46: exp2_lut = 25'd13805598;
      7'd47: exp2_lut = 25'd13955931;
      7'd48: exp2_lut = 25'd14107901;
      7'd49: exp2_lut = 25'd14261526;
      7'd50: exp2_lut = 25'd14416824;
      7'd51: exp2_lut = 25'd14573813;
      7'd52: exp2_lut = 25'd14732511;
      7'd53: exp2_lut = 25'd14892937;
      7'd54: exp2_lut = 25'd15055111;
      7'd55: exp2_lut = 25'd15219050;
      7'd56: exp2_lut = 25'd15384775;
      7'd57: exp2_lut = 25'd15552304;
      7'd58: exp2_lut = 25'd15721658;
      7'd59: exp2_lut = 25'd15892855;
      7'd60: exp2_lut = 25'd16065917;
      7'd61: exp2_lut = 25'd16240863;
      7'd62: exp2_lut = 25'd16417715;
      7'd63: exp2_lut = 25'd16596492;
      7'd64: exp2_lut = 25'd16777216;
      default: exp2_lut = 25'd0;
    endcase
  endfunction
  reg signed [10:0] et, ip; reg signed [40:0] fx; reg [19:0] fr; reg [24:0] t0, t1; reg [38:0] m; reg [24:0] mm;
  always @* begin
    et = 0; ip = 0; fx = 0; fr = 0; t0 = 0; t1 = 0; m = 0; mm = 0;   // temporaries: no latch (20m lint)
    et = $signed({3'b0, t[30:23]}) - 11'sd127;
    if (t[30:23] == 0 || et < -20) y = 32'h3F800000;            // |t| < 2^-20: 2^t = 1
    else if (et >= 8) y = t[31] ? 32'd0 : 32'h7F800000;
    else begin
      fx = {17'd0, 1'b1, t[22:0]};                               // value * 2^23
      fx = (et >= 3) ? (fx << (et - 3)) : (fx >> (3 - et));     // value * 2^20
      if (t[31]) fx = -fx;
      ip = fx >>> 20; fr = fx[19:0];
      t0 = exp2_lut({1'b0, fr[19:14]}); t1 = exp2_lut({1'b0, fr[19:14]} + 7'd1);
      m = {14'd0, t0} * 39'd16384 + (t1 - t0) * fr[13:0];
      mm = m >> 14;
      if (mm[24]) begin mm = mm >> 1; ip = ip + 1; end
      if (ip + 127 <= 0) y = 32'd0;
      else if (ip + 127 >= 255) y = 32'h7F800000;
      else y = {1'b0, ip[7:0] + 8'd127, mm[22:0]};
    end
  end
endmodule

module xcry_recip (input [31:0] x, output [31:0] y);
  function [22:0] recip_lut(input [5:0] k);
    case (k)
      6'd0: recip_lut = 23'd8258552;
      6'd1: recip_lut = 23'd8004397;
      6'd2: recip_lut = 23'd7757886;
      6'd3: recip_lut = 23'd7518678;
      6'd4: recip_lut = 23'd7286455;
      6'd5: recip_lut = 23'd7060915;
      6'd6: recip_lut = 23'd6841772;
      6'd7: recip_lut = 23'd6628760;
      6'd8: recip_lut = 23'd6421624;
      6'd9: recip_lut = 23'd6220124;
      6'd10: recip_lut = 23'd6024034;
      6'd11: recip_lut = 23'd5833138;
      6'd12: recip_lut = 23'd5647233;
      6'd13: recip_lut = 23'd5466125;
      6'd14: recip_lut = 23'd5289632;
      6'd15: recip_lut = 23'd5117578;
      6'd16: recip_lut = 23'd4949800;
      6'd17: recip_lut = 23'd4786138;
      6'd18: recip_lut = 23'd4626444;
      6'd19: recip_lut = 23'd4470576;
      6'd20: recip_lut = 23'd4318396;
      6'd21: recip_lut = 23'd4169776;
      6'd22: recip_lut = 23'd4024592;
      6'd23: recip_lut = 23'd3882727;
      6'd24: recip_lut = 23'd3744068;
      6'd25: recip_lut = 23'd3608507;
      6'd26: recip_lut = 23'd3475943;
      6'd27: recip_lut = 23'd3346275;
      6'd28: recip_lut = 23'd3219412;
      6'd29: recip_lut = 23'd3095262;
      6'd30: recip_lut = 23'd2973739;
      6'd31: recip_lut = 23'd2854762;
      6'd32: recip_lut = 23'd2738250;
      6'd33: recip_lut = 23'd2624129;
      6'd34: recip_lut = 23'd2512324;
      6'd35: recip_lut = 23'd2402767;
      6'd36: recip_lut = 23'd2295390;
      6'd37: recip_lut = 23'd2190129;
      6'd38: recip_lut = 23'd2086922;
      6'd39: recip_lut = 23'd1985709;
      6'd40: recip_lut = 23'd1886433;
      6'd41: recip_lut = 23'd1789040;
      6'd42: recip_lut = 23'd1693475;
      6'd43: recip_lut = 23'd1599688;
      6'd44: recip_lut = 23'd1507630;
      6'd45: recip_lut = 23'd1417253;
      6'd46: recip_lut = 23'd1328513;
      6'd47: recip_lut = 23'd1241364;
      6'd48: recip_lut = 23'd1155764;
      6'd49: recip_lut = 23'd1071672;
      6'd50: recip_lut = 23'd989050;
      6'd51: recip_lut = 23'd907858;
      6'd52: recip_lut = 23'd828060;
      6'd53: recip_lut = 23'd749620;
      6'd54: recip_lut = 23'd672504;
      6'd55: recip_lut = 23'd596679;
      6'd56: recip_lut = 23'd522113;
      6'd57: recip_lut = 23'd448773;
      6'd58: recip_lut = 23'd376631;
      6'd59: recip_lut = 23'd305658;
      6'd60: recip_lut = 23'd235824;
      6'd61: recip_lut = 23'd167104;
      6'd62: recip_lut = 23'd99470;
      6'd63: recip_lut = 23'd32897;
    endcase
  endfunction
  wire [31:0] y0 = {x[31], 8'd253 - x[30:23], recip_lut(x[22:17])};
  wire [31:0] p0, q0, y1, p1, q1;
  xcry_fmul_rn m0 (.a(x), .b(y0), .y(p0));
  xcry_fadd_rn a0 (.a(32'h40000000), .b({~p0[31], p0[30:0]}), .y(q0));
  xcry_fmul_rn m1 (.a(y0), .b(q0), .y(y1));
  xcry_fmul_rn m2 (.a(x), .b(y1), .y(p1));
  xcry_fadd_rn a1 (.a(32'h40000000), .b({~p1[31], p1[30:0]}), .y(q1));
  xcry_fmul_rn m3 (.a(y1), .b(q1), .y(y));
endmodule

// FP32 -> output type (RNE). q = encoded value (low bits), v = its value as FP32 (for resid)
module xcry_cvt (input [31:0] x, input [1:0] dt, output reg [31:0] q, output reg [31:0] v);
  reg signed [10:0] e; reg [3:0] m4; reg [24:0] a; reg [15:0] bf; reg up; reg [7:0] f8; integer sh;
  always @* begin
    case (dt)
      2'd1: begin                                                // BF16
        up = x[15] && ((|x[14:0]) || x[16]);
        bf = x[31:16] + up;
        q = {16'd0, bf}; v = {bf, 16'd0};
      end
      2'd2: begin                                                // FP8 E4M3, saturating at 448
        e = $signed({3'b0, x[30:23]}) - 11'sd127;
        if (x[30:0] >= 32'h43E00000) f8 = {x[31], 7'h7E};       // |x| >= 448
        else if (x[30:23] == 0) f8 = {x[31], 7'h00};
        else if (e >= -6) begin
          m4 = {1'b0, x[22:20]};
          up = x[19] && ((|x[18:0]) || x[20]);
          m4 = m4 + up;
          if (m4[3]) f8 = {x[31], e[3:0] + 4'd8, 3'd0};          // carry: e + 1 (+7 bias)
          else f8 = {x[31], e[3:0] + 4'd7, m4[2:0]};
        end else begin                                           // subnormal: q = round(|x| * 2^9) = round(a >> (14 - e))
          sh = 14 - e;                                           // a = 1.f * 2^23
          a = {1'b1, x[22:0]};
          if (sh > 24) f8 = {x[31], 7'h00};
          else begin
            m4 = a >> sh;
            up = ((a >> (sh - 1)) & 1) && (((a & ((25'd1 << (sh - 1)) - 1)) != 0) || m4[0]);
            m4 = m4 + up;
            f8 = {x[31], 4'd0, 3'd0} | m4;                       // m4 == 8 becomes the smallest normal 0x08
          end
        end
        q = {24'd0, f8};
        if (f8[6:3] == 0) v = (f8[2:0] == 0) ? {f8[7], 31'd0} :
          (f8[2] ? {f8[7], 8'd120, f8[1:0], 21'd0} : f8[1] ? {f8[7], 8'd119, f8[0], 22'd0} : {f8[7], 8'd118, 23'd0});
        else v = {f8[7], {4'd0, f8[6:3]} + 8'd120, f8[2:0], 20'd0};
      end
      default: begin q = x; v = x; end
    endcase
  end
endmodule

// D-016 (task 75): exp and 1/x sit in SH shared lanes (default N / 2 = 32). A slow row (online softmax, NORM, SiLU or
// GELU) takes N / SH cycles: the input row is held and the shared lanes work through one group of SH columns per
// cycle; the other rows take one cycle in the basic lanes (scale, bias, colscale, ROWSCALE, ReLU, resid, convert).
// The caller sends a slow row only every N / SH cycles; out_r returns the row index with the result.
module xcry_drain #(parameter N = 64, parameter SH = N / 2) (
  input clk,
  input in_valid, input [N*32-1:0] in_row, input [7:0] in_r,
  input [31:0] scale, input bias_en, input [N*32-1:0] bias, input cs_en, input [N*32-1:0] colscale,
  input [1:0] mask, input [1:0] rowop, input [1:0] act, input resid, input [1:0] odt,
  input [127:0] stat_in,                                         // {x, a, l, m} (m in bits 31:0)
  output reg out_valid, output reg [N*32-1:0] out_row, output reg [127:0] stat_out, output reg [7:0] out_r
);
  localparam H = N / SH;
  wire slow = rowop == 2'd1 || rowop == 2'd2 || act == 2'd1 || act == 2'd2;
  reg [7:0] ph = 0;                                              // group of columns in the shared lanes
  reg [N*32-1:0] h_row; reg [7:0] h_r; reg [127:0] h_stat;       // slow row held for groups 1 .. H - 1
  wire [N*32-1:0] row_i = ph != 0 ? h_row : in_row;
  wire [7:0] r_i = ph != 0 ? h_r : in_r;
  wire [127:0] st_i = ph != 0 ? h_stat : stat_in;
  wire act_v = in_valid || ph != 0;
  wire [31:0] m_old = st_i[31:0], l_old = st_i[63:32], a_old = st_i[95:64];
  wire [31:0] v3 [0:N-1];
  wire keep [0:N-1];
  genvar j, k;
  // ---- scale, bias, colscale, mask (basic lanes)
  generate for (j = 0; j < N; j = j + 1) begin : pre
    wire [31:0] v1, v2b, v3c;
    xcry_fmul_rn ms (.a(row_i[j*32 +: 32]), .b(scale), .y(v1));
    xcry_fadd_rn ab (.a(v1), .b(bias[j*32 +: 32]), .y(v2b));
    wire [31:0] v2 = bias_en ? v2b : v1;
    xcry_fmul_rn mc (.a(v2), .b(colscale[j*32 +: 32]), .y(v3c));
    assign v3[j] = cs_en ? v3c : v2;
    assign keep[j] = (mask == 2'd0) || (mask == 2'd1 ? (j <= r_i) : (j < r_i));
  end endgenerate
  // ---- row maximum over kept lanes (online softmax), row exp / 1/x
  reg [31:0] rmax; integer q;
  always @* begin
    rmax = 32'hFF800000;
    for (q = 0; q < N; q = q + 1) if (keep[q] && fgt(v3[q], rmax)) rmax = v3[q];
  end
  wire [31:0] m_new = fgt(rmax, m_old) ? rmax : m_old;
  wire [31:0] nm = {~m_new[31], m_new[30:0]};
  wire [31:0] dal, al_e;
  xcry_fadd_rn ad (.a(m_old), .b(nm), .y(dal));
  xcry_exp ea (.x(dal), .y(al_e));
  wire [31:0] al = (m_old == 32'hFF800000) ? 32'd0 : al_e;
  wire [31:0] rl;
  xcry_recip rr (.x(l_old), .y(rl));
  // ---- shared lanes: column ph * SH + k of a slow row
  wire [31:0] ps [0:SH-1];                                       // P (online softmax)
  wire [31:0] v6s [0:SH-1];
  generate for (k = 0; k < SH; k = k + 1) begin : shr
    reg [31:0] x; reg kp; integer g;
    always @* begin
      x = v3[k]; kp = keep[k];
      for (g = 1; g < H; g = g + 1) if (ph == g) begin x = v3[g*SH + k]; kp = keep[g*SH + k]; end
    end
    wire [31:0] dx, ex, yn, yr;
    xcry_fadd_rn sb (.a(x), .b(nm), .y(dx));
    xcry_exp e1 (.x(dx), .y(ex));
    assign ps[k] = kp ? ex : 32'd0;
    wire [31:0] v4 = kp ? x : 32'd0;
    xcry_fmul_rn mn (.a(v4), .b(rl), .y(yn));
    xcry_fmul_rn mr (.a(v4), .b(a_old), .y(yr));
    wire [31:0] v5 = rowop == 2'd1 ? ps[k] : rowop == 2'd2 ? yn : rowop == 2'd3 ? yr : v4;
    // act: SiLU x / (1 + e^-x); GELU (tanh form) = x / (1 + e^-u), u = 1.5957691 (x + 0.044715 x^3)
    wire [31:0] x2, x3, c3, s3, u, nu, eu, den, rd, ya;
    xcry_fmul_rn g1 (.a(v5), .b(v5), .y(x2));
    xcry_fmul_rn g2 (.a(x2), .b(v5), .y(x3));
    xcry_fmul_rn g3 (.a(x3), .b(32'h3D372713), .y(c3));          // 0.044715
    xcry_fadd_rn g4 (.a(v5), .b(c3), .y(s3));
    xcry_fmul_rn g5 (.a(s3), .b(32'h3FCC422A), .y(u));           // 2 * 0.7978845608
    assign nu = act == 2'd2 ? {~u[31], u[30:0]} : {~v5[31], v5[30:0]};
    xcry_exp e2 (.x(nu), .y(eu));
    xcry_fadd_rn g6 (.a(32'h3F800000), .b(eu), .y(den));
    xcry_recip g7 (.x(den), .y(rd));
    xcry_fmul_rn g8 (.a(v5), .b(rd), .y(ya));
    wire big = !nu[31] && nu[30:0] >= 31'h42B00000;              // 0.3.7: e^-u overflows FP32 past 88: result 0
    assign v6s[k] = act == 2'd3 ? (v5[31] ? 32'd0 : v5) : act == 2'd0 ? v5 : (big ? {v5[31], 31'd0} : ya);   // -0 for x << 0, as xcrysim
  end endgenerate
  // ---- basic lanes: ROWSCALE, ReLU, resid, convert; slow rows take the shared result of their column
  reg [31:0] sv6 [0:N-1]; reg [31:0] sp [0:N-1];                 // shared results of the earlier groups
  wire [31:0] p [0:N-1];
  wire [31:0] o [0:N-1];
  generate for (j = 0; j < N; j = j + 1) begin : post
    wire [31:0] v4 = keep[j] ? v3[j] : 32'd0;
    wire [31:0] yr;
    xcry_fmul_rn mr (.a(v4), .b(a_old), .y(yr));
    wire [31:0] v5 = rowop == 2'd3 ? yr : v4;
    wire [31:0] v6b = act == 2'd3 ? (v5[31] ? 32'd0 : v5) : v5;
    wire cur = ph == j / SH;
    assign p[j] = cur ? ps[j % SH] : sp[j];
    wire [31:0] v6 = slow ? (cur ? v6s[j % SH] : sv6[j]) : v6b;
    wire [31:0] hq, hv, lo, oq, ov;
    xcry_cvt ch (.x(v6), .dt(odt), .q(hq), .v(hv));
    xcry_fadd_rn rs (.a(v6), .b({~hv[31], hv[30:0]}), .y(lo));
    xcry_cvt co (.x(resid ? lo : v6), .dt(odt), .q(oq), .v(ov));
    assign o[j] = oq;
  end endgenerate
  // ---- row sum of P (pairwise tree) and l_new = l_old * al + sum
  wire [31:0] tr [0:2*N-2];
  generate for (j = 0; j < N; j = j + 1) begin : lf
    assign tr[N - 1 + j] = p[j];
  end
  for (j = N - 2; j >= 0; j = j - 1) begin : nd
    xcry_fadd_rn s (.a(tr[2*j + 1]), .b(tr[2*j + 2]), .y(tr[j]));
  end endgenerate
  wire [31:0] la, l_new;
  xcry_fmul_rn ml (.a(l_old), .b(al), .y(la));
  xcry_fadd_rn al2 (.a(la), .b(tr[0]), .y(l_new));
  integer c;
  always @(posedge clk) begin
    out_valid <= 1'b0;
    if (act_v) begin
      if (slow && ph != H - 1) begin                             // keep this group's shared results, next group
        for (c = 0; c < N; c = c + 1) if (c / SH == ph) begin sv6[c] <= v6s[c % SH]; sp[c] <= ps[c % SH]; end
        if (ph == 0) begin h_row <= in_row; h_r <= in_r; h_stat <= stat_in; end
        ph <= ph + 1;
      end else begin
        out_valid <= 1'b1; out_r <= r_i; ph <= 0;
        for (c = 0; c < N; c = c + 1) out_row[c*32 +: 32] <= o[c];
        stat_out <= rowop == 2'd1 ? {32'd0, al, l_new, m_new} : st_i;
      end
    end
  end
endmodule
