// Xcry 0.4.5 RTL (task 85, chip revision E, Xcry_Zkvrot): rotation engine of DMA.ROPE / DMA.ROPE2 (rotate-half RoPE).
//
// xcry_dma first moves the rows (DMA.ROPE: source -> destination; DMA.ROPE2: source -> raw destination, then the
// columns [R, dst.cols) raw -> destination), then starts this engine. For every row r < nrows it
//   1. reads four streams from the tile SRAM (3 read ports, up to 3 lines per cycle, one stream at a time):
//        lo  = X[r][0, h), hi = X[r][h, R)            (X = destination for DMA.ROPE, raw rows for DMA.ROPE2)
//        cos = CS[pos[r]][0, h), sin = CS[pos[r]][h, R)
//      each stream is at most 256 bytes (h <= 64 pairs of FP32) and may start anywhere in a line (<= 5 lines);
//   2. aligns each stream once (byte shift by its start offset inside the first line);
//   3. rotates LANES pairs per cycle, each product and the sum rounded to FP32 as in xcrysim:
//        y_lo = x_lo c - x_hi s,  y_hi = x_hi c + x_lo s,  then RNE to the element type (FP32, BF16, FP8 E4M3);
//   4. sends the two halves of the rotated row to the destination as chunks of at most WB bytes (o_* handshake;
//      xcry_dma turns each into a data flit to this tile, written by the network interface sink).
// The rows are worked one after another (no overlap of reading row r + 1 with writing row r): the RTL cycle count is
// what this prototype does, not a bound. Subnormal inputs and products flush to zero (xcry_fmul_rn / fadd_rn).
// Parameters: LANES = pairs per cycle (16 or 32), WB = bytes per output chunk (64 or 128, the DMA write width).
// Defaults LANES = 16 and WB = 64 are the rev E choice (D-019, Uroš 17 Dec 2026); 32 / 128 stay for comparison.
module xcry_rope #(parameter LANES = 16, parameter WB = 64) (
  input clk, input rst,
  input go, input [127:0] X, input [127:0] Y, input [127:0] CS, input [15:0] nrows,
  output reg [7:0] row, input [31:0] pos,
  output reg [2:0] m_req, output reg [95:0] m_addr, input [2:0] m_gnt, input [2:0] m_rvalid, input [1535:0] m_rdata,
  output o_v, output [7:0] o_len, output [39:0] o_addr, output [WB*8-1:0] o_data, input o_r,
  output busy
);
  localparam S_IDLE = 3'd0, S_RD = 3'd1, S_AL = 3'd2, S_CMP = 3'd3, S_WR = 3'd4;
  localparam SB = 2048;                         // bits per aligned stream (256 bytes)
  reg [2:0] st; assign busy = st != S_IDLE;
  // descriptor fields (local SRAM offsets; xcry_dma checks the bases)
  wire [31:0] xb = X[31:0], yb = Y[31:0], cb = CS[31:0];
  wire [23:0] xs = X[95:72], ys = Y[95:72], cstr = CS[95:72];
  wire [7:0] R = CS[63:56];                     // rotated columns (<= 128, even; checked by xcry_dma)
  wire [6:0] h = R[7:1];
  wire [3:0] dt = Y[99:96], cdt = CS[99:96];
  wire [2:0] eb = (dt == 4'd0) ? 3'd4 : (dt == 4'd3) ? 3'd1 : 3'd2;      // FP32, FP8 E4M3, BF16
  wire [2:0] ec = (cdt == 4'd0) ? 3'd4 : 3'd2;
  wire [9:0] hx = h * eb, hc = h * ec;          // bytes of one half of x / of cos-sin
  // the four streams of row `row`: 0 lo, 1 hi, 2 cos, 3 sin
  reg [1:0] s; reg [2:0] l;                     // stream being read, next line of it
  wire [31:0] xrow = xb + row * xs, crow = cb + pos * cstr;
  // start address and length of each stream (wires: Yosys takes a function with constant arguments for a constant)
  wire [31:0] sa0 = xrow, sa1 = xrow + hx, sa2 = crow, sa3 = crow + hc;
  wire [31:0] a_s = (s == 2'd0) ? sa0 : (s == 2'd1) ? sa1 : (s == 2'd2) ? sa2 : sa3;
  wire [9:0] sl_s = s[1] ? hc : hx;
  wire [2:0] nl = (a_s[5:0] + sl_s + 63) >> 6;  // lines of stream s (<= 5)
  reg [511:0] LB [0:19]; reg [19:0] got;          // line l of stream k at k * 5 + l
  reg [1:0] ts [0:2]; reg [2:0] tl [0:2];       // tag of the line each port returns
  wire [4:0] nd0 = (5'd1 << ((sa0[5:0] + hx + 63) >> 6)) - 1, nd1 = (5'd1 << ((sa1[5:0] + hx + 63) >> 6)) - 1;
  wire [4:0] nd2 = (5'd1 << ((sa2[5:0] + hc + 63) >> 6)) - 1, nd3 = (5'd1 << ((sa3[5:0] + hc + 63) >> 6)) - 1;
  wire all_got = got == {nd3, nd2, nd1, nd0};
  integer p, q, k;
  always @* begin
    m_req = 3'b0; m_addr = 96'd0;
    if (st == S_RD && l < nl)
      for (p = 0; p < 3; p = p + 1)
        if (l + p < nl) begin m_req[p] = 1'b1; m_addr[p*32 +: 32] = (a_s >> 6) + l + p; end
  end
  // aligned streams; the compute step takes LANES elements from the bottom and shifts
  reg [SB-1:0] A [0:3];
  reg [SB-1:0] OLO, OHI;
  reg [6:0] t;                                  // pairs done
  // ---------------- lanes
  wire [LANES*32-1:0] ylo, yhi;
  genvar g;
  generate for (g = 0; g < LANES; g = g + 1) begin : ln
    wire [31:0] rlo = (eb == 3'd4) ? A[0][g*32 +: 32] : (eb == 3'd2) ? {16'd0, A[0][g*16 +: 16]} : {24'd0, A[0][g*8 +: 8]};
    wire [31:0] rhi = (eb == 3'd4) ? A[1][g*32 +: 32] : (eb == 3'd2) ? {16'd0, A[1][g*16 +: 16]} : {24'd0, A[1][g*8 +: 8]};
    wire [31:0] rc = (ec == 3'd4) ? A[2][g*32 +: 32] : {16'd0, A[2][g*16 +: 16]};
    wire [31:0] rs = (ec == 3'd4) ? A[3][g*32 +: 32] : {16'd0, A[3][g*16 +: 16]};
    wire [31:0] xlo, xhi, c, sn, p1, p2, p3, p4, lo, hi, qlo, qhi, vlo, vhi;
    xcry_ldcvt l0 (.dt(dt), .raw(rlo), .y(xlo));
    xcry_ldcvt l1 (.dt(dt), .raw(rhi), .y(xhi));
    xcry_ldcvt l2 (.dt(cdt), .raw(rc), .y(c));
    xcry_ldcvt l3 (.dt(cdt), .raw(rs), .y(sn));
    xcry_fmul_rn m1 (.a(xlo), .b(c), .y(p1));
    xcry_fmul_rn m2 (.a(xhi), .b(sn), .y(p2));
    xcry_fmul_rn m3 (.a(xhi), .b(c), .y(p3));
    xcry_fmul_rn m4 (.a(xlo), .b(sn), .y(p4));
    xcry_fadd_rn a1 (.a(p1), .b({~p2[31], p2[30:0]}), .y(lo));
    xcry_fadd_rn a2 (.a(p3), .b(p4), .y(hi));
    xcry_cvt c1 (.x(lo), .dt((dt == 4'd0) ? 2'd0 : (dt == 4'd1) ? 2'd1 : 2'd2), .q(qlo), .v(vlo));
    xcry_cvt c2 (.x(hi), .dt((dt == 4'd0) ? 2'd0 : (dt == 4'd1) ? 2'd1 : 2'd2), .q(qhi), .v(vhi));
    assign ylo[g*32 +: 32] = qlo; assign yhi[g*32 +: 32] = qhi;
  end endgenerate
  // packed results of one step (LANES elements of eb bytes)
  reg [LANES*32-1:0] plo, phi;
  always @* begin
    plo = 0; phi = 0;
    for (k = 0; k < LANES; k = k + 1)
      case (eb)
        3'd4: begin plo[k*32 +: 32] = ylo[k*32 +: 32]; phi[k*32 +: 32] = yhi[k*32 +: 32]; end
        3'd2: begin plo[k*16 +: 16] = ylo[k*32 +: 16]; phi[k*16 +: 16] = yhi[k*32 +: 16]; end
        default: begin plo[k*8 +: 8] = ylo[k*32 +: 8]; phi[k*8 +: 8] = yhi[k*32 +: 8]; end
      endcase
  end
  // ---------------- output: half 0 (lo) then half 1 (hi), chunks of WB bytes
  reg half, wl; reg [9:0] woff; reg [SB-1:0] OB;
  wire [9:0] wrem = hx - woff;
  assign o_v = st == S_WR && !wl;
  assign o_len = (wrem > WB) ? WB : wrem[7:0];
  assign o_addr = {8'd0, yb + row * ys + (half ? hx : 10'd0) + woff};
  assign o_data = OB[WB*8-1:0];
  always @(posedge clk) begin
    if (rst) begin st <= S_IDLE; row <= 0; end
    else case (st)
      S_IDLE: if (go) begin st <= S_RD; row <= 0; s <= 0; l <= 0; got <= 0; end
      S_RD: begin
        // issue: advance by the granted prefix (a port granted after a refused one is asked again)
        if (l < nl) begin
          if (m_gnt[0] && m_gnt[1] && m_gnt[2]) l <= l + 3;
          else if (m_gnt[0] && m_gnt[1]) l <= l + 2;
          else if (m_gnt[0]) l <= l + 1;
        end else if (s != 2'd3) begin s <= s + 1; l <= 0; end
        for (q = 0; q < 3; q = q + 1) if (m_gnt[q]) begin ts[q] <= s; tl[q] <= l + q; end
        for (q = 0; q < 3; q = q + 1) if (m_rvalid[q]) begin LB[ts[q] * 5 + tl[q]] <= m_rdata[q*512 +: 512]; got[ts[q] * 5 + tl[q]] <= 1'b1; end
        if (all_got && s == 2'd3 && l >= nl) st <= S_AL;
      end
      S_AL: begin
        A[0] <= {LB[4], LB[3], LB[2], LB[1], LB[0]} >> (sa0[5:0] * 8);
        A[1] <= {LB[9], LB[8], LB[7], LB[6], LB[5]} >> (sa1[5:0] * 8);
        A[2] <= {LB[14], LB[13], LB[12], LB[11], LB[10]} >> (sa2[5:0] * 8);
        A[3] <= {LB[19], LB[18], LB[17], LB[16], LB[15]} >> (sa3[5:0] * 8);
        t <= 0; OLO <= 0; OHI <= 0; st <= S_CMP;
      end
      S_CMP: begin
        // place the step's results at pair t; shift the streams by LANES elements
        case (eb)
          3'd4: begin OLO[t*32 +: LANES*32] <= plo; OHI[t*32 +: LANES*32] <= phi; end
          3'd2: begin OLO[t*16 +: LANES*16] <= plo[LANES*16-1:0]; OHI[t*16 +: LANES*16] <= phi[LANES*16-1:0]; end
          default: begin OLO[t*8 +: LANES*8] <= plo[LANES*8-1:0]; OHI[t*8 +: LANES*8] <= phi[LANES*8-1:0]; end
        endcase
        A[0] <= A[0] >> (LANES * eb * 8); A[1] <= A[1] >> (LANES * eb * 8);
        A[2] <= A[2] >> (LANES * ec * 8); A[3] <= A[3] >> (LANES * ec * 8);
        t <= t + LANES;
        if (t + LANES >= h) begin st <= S_WR; half <= 0; woff <= 0; wl <= 1'b1; end
      end
      S_WR: begin
        if (wl) begin OB <= OLO; wl <= 1'b0; end
        else if (o_r) begin
          if (woff + o_len < hx) begin woff <= woff + o_len; OB <= OB >> (WB * 8); end
          else if (!half) begin half <= 1'b1; woff <= 0; OB <= OHI; end
          else if (row + 1 < nrows) begin
            row <= row + 1; st <= S_RD; s <= 0; l <= 0; got <= 0;
          end else st <= S_IDLE;
        end
      end
      default: st <= S_IDLE;
    endcase
  end
endmodule
