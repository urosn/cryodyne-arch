// Xcry 0.4.5 RTL (task 85, chip revision E, Xcry_Zkvrot): rotation engine of DMA.ROPE / DMA.ROPE2 (rotate-half RoPE).
//
// xcry_dma first moves the rows (DMA.ROPE: source -> destination, skipped when the source is in this tile's SRAM, has
// the destination's shape and R = cols, and is the destination itself or apart from it; DMA.ROPE2: source -> raw
// destination, then the columns [R, dst.cols) raw -> destination), then starts this engine. For every row r < nrows it
//   1. reads four streams from the tile SRAM (3 read ports, up to 3 lines per cycle, one stream at a time):
//        lo  = X[r][0, h), hi = X[r][h, R)            (X = source or destination for DMA.ROPE, raw rows for DMA.ROPE2)
//        cos = CS[pos[r]][0, h), sin = CS[pos[r]][h, R)
//      each stream is at most 256 bytes (h <= 64 pairs of FP32) and may start anywhere in a line (<= 5 lines);
//   2. aligns each stream once (byte shift by its start offset inside the first line);
//   3. rotates LANES pairs per cycle, each product and the sum rounded to FP32 as in xcrysim:
//        y_lo = x_lo c - x_hi s,  y_hi = x_hi c + x_lo s,  then RNE to the element type (FP32, BF16, FP8 E4M3);
//   4. sends the two halves of the rotated row to the destination as chunks of at most WB bytes (o_* handshake;
//      xcry_dma turns each into a data flit to this tile, written by the network interface sink).
// The three stages overlap (task 85, cycle check against equation (2) of CHANGES_v0.4.5): stage 1 reads row r + 1
// while stage 2 rotates row r and stage 3 writes row r - 1 (its two halves held in OBL / OBH). With FP8 rows of
// R = 128 the engine takes ceil(h / LANES) cycles a row plus about 8 cycles of fill, the lane term of equation (2);
// see results/rope_cycles.md. Stage 1 needs about 3 cycles a row (the 4 streams through 3 read ports), so with 32
// lanes the reading, not the lanes, limits the engine. Subnormal inputs and products flush to zero
// (xcry_fmul_rn / fadd_rn), and an exactly zero result is +0 where xcrysim can give -0.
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
  localparam SB = 2048;                         // bits per aligned stream (256 bytes)
  // descriptor fields (local SRAM offsets; xcry_dma checks the bases)
  wire [31:0] xb = X[31:0], yb = Y[31:0], cb = CS[31:0];
  wire [23:0] xs = X[95:72], ys = Y[95:72], cstr = CS[95:72];
  wire [7:0] R = CS[63:56];                     // rotated columns (<= 128, even; checked by xcry_dma)
  wire [6:0] h = R[7:1];
  wire [3:0] dt = Y[99:96], cdt = CS[99:96];
  wire [2:0] eb = (dt == 4'd0) ? 3'd4 : (dt == 4'd3) ? 3'd1 : 3'd2;      // FP32, FP8 E4M3, BF16
  wire [2:0] ec = (cdt == 4'd0) ? 3'd4 : 3'd2;
  wire [9:0] hx = h * eb, hc = h * ec;          // bytes of one half of x / of cos-sin
  // ================= stage 1, read: the four streams of row `row` (0 lo, 1 hi, 2 cos, 3 sin) into LB
  reg rdo;                                      // rows left to read (LB holds row `row` once all_got)
  wire [31:0] xrow = xb + row * xs, crow = cb + pos * cstr;
  wire [31:0] sa0 = xrow, sa1 = xrow + hx, sa2 = crow, sa3 = crow + hc;
  wire [4:0] nd0 = (5'd1 << ((sa0[5:0] + hx + 63) >> 6)) - 1, nd1 = (5'd1 << ((sa1[5:0] + hx + 63) >> 6)) - 1;
  wire [4:0] nd2 = (5'd1 << ((sa2[5:0] + hc + 63) >> 6)) - 1, nd3 = (5'd1 << ((sa3[5:0] + hc + 63) >> 6)) - 1;
  wire [19:0] need = {nd3, nd2, nd1, nd0};      // line l of stream k at k * 5 + l
  reg [511:0] LB [0:19]; reg [19:0] got, inf;  // inf: granted, data not back yet (never asked twice)
  reg [4:0] c;                                  // next line (k * 5 + l) not yet granted
  reg [4:0] tk [0:2];                           // line each port returns (one-cycle SRAM latency)
  // the next three needed lines from c on, over all four streams (3 read ports, up to 3 lines a cycle)
  reg [4:0] ix [0:2]; integer cnt, kk, p, q, k;
  always @* begin
    cnt = 0; ix[0] = 0; ix[1] = 0; ix[2] = 0;
    for (kk = 0; kk < 20; kk = kk + 1)
      if (kk >= c && need[kk] && !got[kk] && !inf[kk] && cnt < 3) begin ix[cnt] = kk; cnt = cnt + 1; end
  end
  wire [31:0] la [0:19];                        // SRAM line of entry k * 5 + l
  genvar gl;
  generate for (gl = 0; gl < 20; gl = gl + 1) begin : lad
    wire [31:0] sb = (gl / 5 == 0) ? sa0 : (gl / 5 == 1) ? sa1 : (gl / 5 == 2) ? sa2 : sa3;
    assign la[gl] = (sb >> 6) + gl % 5;
  end endgenerate
  always @* begin
    m_req = 3'b0; m_addr = 96'd0;
    if (rdo && !all_got)
      for (p = 0; p < 3; p = p + 1)
        if (p < cnt) begin m_req[p] = 1'b1; m_addr[p*32 +: 32] = la[ix[p]]; end
  end
  wire [1:0] ng = (m_req[0] && m_gnt[0]) ? ((m_req[1] && m_gnt[1]) ? ((m_req[2] && m_gnt[2]) ? 2'd3 : 2'd2) : 2'd1) : 2'd0;
  wire all_got = (got & need) == need;
  // ================= stage 2, align and rotate row `crw`: LANES pairs a cycle
  reg [SB-1:0] A [0:3];
  reg [SB-1:0] OLO, OHI;
  reg [6:0] t;                                  // pairs done
  reg ca, cfin; reg [7:0] crw;                  // a row in the lanes; its results are complete (waiting for stage 3)
  // ================= stage 3, write row `wrw`: half 0 (lo) then half 1 (hi), chunks of WB bytes
  reg wa, half; reg [9:0] woff; reg [7:0] wrw; reg [SB-1:0] OBL, OBH;
  wire [9:0] wrem = hx - woff;
  assign o_len = (wrem > WB) ? WB : wrem[7:0];
  wire wend = wa && o_r && half && woff + o_len >= hx;    // last chunk of the row leaves this cycle
  wire wfree = !wa || wend;
  wire last = ca && !cfin && t + LANES >= h;    // the lanes do the last step of row crw this cycle
  wire hand = (last || cfin) && wfree;          // results of stage 2 move to stage 3
  wire take = rdo && all_got && (!ca || hand);  // stage 2 takes the row in LB (align into A)
  assign busy = rdo || ca || wa;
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
  // results of the current step placed at pair t
  reg [SB-1:0] nlo, nhi;
  always @* begin
    nlo = OLO; nhi = OHI;
    case (eb)
      3'd4: begin nlo[t*32 +: LANES*32] = plo; nhi[t*32 +: LANES*32] = phi; end
      3'd2: begin nlo[t*16 +: LANES*16] = plo[LANES*16-1:0]; nhi[t*16 +: LANES*16] = phi[LANES*16-1:0]; end
      default: begin nlo[t*8 +: LANES*8] = plo[LANES*8-1:0]; nhi[t*8 +: LANES*8] = phi[LANES*8-1:0]; end
    endcase
  end
  assign o_v = wa;
  assign o_addr = {8'd0, yb + wrw * ys + (half ? hx : 10'd0) + woff};
  assign o_data = half ? OBH[WB*8-1:0] : OBL[WB*8-1:0];
  always @(posedge clk) begin
    if (rst) begin rdo <= 1'b0; ca <= 1'b0; cfin <= 1'b0; wa <= 1'b0; row <= 0; end
    else begin
      // ---------- stage 1
      if (go) begin rdo <= 1'b1; row <= 0; c <= 0; got <= 0; inf <= 0; end
      else if (take) begin
        c <= 0; got <= 0; inf <= 0;
        if (row + 1 < nrows) row <= row + 1; else rdo <= 1'b0;
      end else if (ng != 0) c <= ix[ng - 1] + 1;
      // a port granted out of order (bank conflict) still brings its line; a line is asked once per row, so no
      // answer can arrive after the row is taken (the guard on go / take is for safety only)
      for (q = 0; q < 3; q = q + 1) if (m_req[q] && m_gnt[q]) begin tk[q] <= ix[q]; if (!go && !take) inf[ix[q]] <= 1'b1; end
      for (q = 0; q < 3; q = q + 1) if (m_rvalid[q] && !go && !take) begin
        LB[tk[q]] <= m_rdata[q*512 +: 512]; got[tk[q]] <= 1'b1; inf[tk[q]] <= 1'b0;
      end
      // ---------- stage 2
      if (ca && !cfin) begin
        // place the step's results at pair t (nlo / nhi); shift the streams by LANES elements
        OLO <= nlo; OHI <= nhi;
        A[0] <= A[0] >> (LANES * eb * 8); A[1] <= A[1] >> (LANES * eb * 8);
        A[2] <= A[2] >> (LANES * ec * 8); A[3] <= A[3] >> (LANES * ec * 8);
        t <= t + LANES;
        if (last) cfin <= 1'b1;
      end
      if (hand) begin ca <= 1'b0; cfin <= 1'b0; end
      if (take) begin                           // after the shift above: the new row wins
        A[0] <= {LB[4], LB[3], LB[2], LB[1], LB[0]} >> (sa0[5:0] * 8);
        A[1] <= {LB[9], LB[8], LB[7], LB[6], LB[5]} >> (sa1[5:0] * 8);
        A[2] <= {LB[14], LB[13], LB[12], LB[11], LB[10]} >> (sa2[5:0] * 8);
        A[3] <= {LB[19], LB[18], LB[17], LB[16], LB[15]} >> (sa3[5:0] * 8);
        t <= 0; OLO <= 0; OHI <= 0; ca <= 1'b1; cfin <= 1'b0; crw <= row;
      end
      // ---------- stage 3
      if (hand) begin
        OBL <= cfin ? OLO : nlo; OBH <= cfin ? OHI : nhi;
        wrw <= crw; wa <= 1'b1; half <= 1'b0; woff <= 0;
      end else if (wa && o_r) begin
        if (woff + o_len < hx) begin
          woff <= woff + o_len;
          if (half) OBH <= OBH >> (WB * 8); else OBL <= OBL >> (WB * 8);
        end else if (!half) begin half <= 1'b1; woff <= 0; end
        else wa <= 1'b0;
      end
    end
  end
endmodule
