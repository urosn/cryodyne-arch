// Xcry 0.3.7 RTL (task 20h): state unit STU.GDN of a tile, W = 128 lanes (stu_macs_per_cycle).
//
// STU.GDN td_n, td_g (asynchronous, semaphores w / s like the MX orders): S = td[n] (dv x dk <= 128 x 128),
// K = td[n+1], V = td[n+2], Q = td[n+3] (T rows each), O = td[n+4], g = td[rs2] (T x 2 FP32: alpha, beta).
// For each token t and each row i of S (one pass over the rows, 3 cycles a row = ceil(3 dv dk / W) per token
// for dk = 128):
//   cycle 0  s = a_t s_i                      (128 multipliers)
//   cycle 1  u = s . k_t ;  s_i = s + b_t ((v_t[i] - u) k_t)   (products, a pairwise adder tree, the update)
//   cycle 2  o_t[i] = s_i . q_t
// The state stays in the unit (128 x 128 FP32 = 64 KB of registers here; SRAM macros in the product): it is read
// once at the start and written once at the end, as xcrysim (S read and written once per order).
// Rows of K, V, Q, g are read before each token and O[t] is written after it through two 64-byte SRAM ports
// (no overlap with the arithmetic in the prototype: ~15 cycles per token more than xcrysim, task 61).
// Types: S, K, V, Q, g in FP32 / BF16 / FP16 / FP8 / INT8; S and O written as FP32, BF16 or FP16 (RNE, clip
// to the type's maximum as xcrysim fp.quantize). Rounding: every elementwise step rounds as numpy float32;
// the dot products use a pairwise tree (numpy's sgemv order is not specified, so results agree to ~1e-6).
// Rev E (task 85): STU.DSCALE (ord_op 7, Xcry_Zdgate): S = S Diag(a), one row a cycle after reading a.
// STU.GDN.V (ord_op 0 with ord_var = 1, Xcry_Zdelta): g row t = [a (dk), b (dk), c (dv)], read as three row
// pieces; k and v are multiplied by b and c as they arrive (128 more multipliers), then the row pass is the one
// of STU.GDN with the vector a in cycle 0 (S_i * a), b * k in the dot product u and beta = 1.
module xcry_tofp16 (input [31:0] x, output reg [15:0] h);
  reg signed [9:0] e; reg [10:0] m; reg up; reg [23:0] a; integer sh; reg [23:0] rm;
  always @* begin
    e = 0; m = 0; up = 0; a = 0; sh = 0; rm = 0;   // temporaries: no latch (20m lint)
    e = $signed({2'b0, x[30:23]}) - 10'sd127;
    if (x[30:0] > 31'h477FE000) h = {x[31], 15'h7BFF};                 // |x| > 65504: clip
    else if (x[30:23] == 0) h = {x[31], 15'd0};
    else if (e >= -14) begin
      m = {1'b0, x[22:13]};
      up = x[12] && ((|x[11:0]) || x[13]);
      m = m + up;
      h = {x[31], 15'd0} + {1'b0, e[4:0] + 5'd15, 10'd0} + {5'd0, m};   // carry moves into the exponent
    end else begin
      sh = -e - 1;                                                      // h = round(1.f * 2^(e + 24)) = round(a >> sh)
      a = {1'b1, x[22:0]};
      if (sh > 24) h = {x[31], 15'd0};
      else begin
        m = a >> sh;
        rm = a & ((24'd1 << sh) - 24'd1);
        up = rm[sh - 1] && ((rm & ((24'd1 << (sh - 1)) - 24'd1)) != 0 || m[0]);
        h = {x[31], 15'd0} | (m + up);
      end
    end
  end
endmodule

module xcry_stu #(parameter W = 128) (
  input clk, input rst,
  input ord_valid, output ord_ready, input [6*128-1:0] ord_td, input [3:0] ord_w, input [4:0] ord_s,
  input [2:0] ord_op, input [31:0] ord_f, input ord_var,
  output sw_want, output [3:0] sw_sem, input sw_grant,
  output reg done_v, output reg [4:0] done_s, output reg trap_v, output reg [7:0] trap_code,
  output reg [1:0] m_req, output reg [1:0] m_we, output reg [63:0] m_addr, output reg [1023:0] m_wdata,
  output reg [127:0] m_wbe, input [1:0] m_gnt, input [1:0] m_rvalid, input [1023:0] m_rdata,
  output busy, output reg [63:0] busy_cycles
);
  // ---------------- queue (2 orders)
  reg [6*128-1:0] q_td [0:1]; reg [3:0] q_w [0:1]; reg [4:0] q_s [0:1]; reg [2:0] q_op [0:1]; reg [31:0] q_f [0:1];
  reg q_v [0:1]; reg vec;
  reg [1:0] qn;
  assign ord_ready = qn < 2;
  localparam S_IDLE = 0, S_LDS = 1, S_TOK = 2, S_ROW = 3, S_OUT = 4, S_STS = 5, S_SC = 6, S_SV = 7, S_RW = 8, S_DS = 9;
  reg [3:0] st;
  // task 68: synchronous ops (ord_op 1 LD, 2 ST, 3 SCALE, 4 RANK1, 5 DELTA, 6 QRY; 0 = STU.GDN). The core waits
  // until the unit is idle. The state S kept between them is the same register array STU.GDN uses: STU.GDN
  // overwrites it, so an op after STU.GDN needs a new STU.LD (trap otherwise; xcrysim keeps the two apart).
  reg [2:0] sop; reg [127:0] TA, TB, TR, TW; reg loaded;
  assign busy = st != S_IDLE || qn != 0;
  assign sw_want = qn != 0 && st == S_IDLE; assign sw_sem = q_w[0];
  wire start = sw_want && sw_grant;
  // ---------------- order
  reg [127:0] TS, TK, TV, TQ, TO, TG; reg [4:0] os;
  function [39:0] f_base(input [127:0] d); f_base = d[39:0]; endfunction
  function [15:0] f_rows(input [127:0] d); f_rows = d[55:40]; endfunction
  function [15:0] f_cols(input [127:0] d); f_cols = d[71:56]; endfunction
  function [23:0] f_str(input [127:0] d); f_str = d[95:72]; endfunction
  function [3:0] f_dt(input [127:0] d); f_dt = d[99:96]; endfunction
  function [2:0] f_eb(input [3:0] dt); case (dt) 4'd0, 4'd8: f_eb = 4; 4'd1, 4'd2: f_eb = 2; default: f_eb = 1; endcase endfunction
  wire [7:0] dv = f_rows(TS), dk = f_cols(TS);
  wire [15:0] T = f_rows(TK);
  // ---------------- state, token vectors
  reg [W*32-1:0] S [0:127];
  reg [W*32-1:0] kv, qv, vv, ov; reg [31:0] ga, gb;
  reg [W*32-1:0] av, bv, cv, bkv;               // rev E: gate vectors, b * k
  // ---------------- row mover: reads (rd) or writes (wr) one row of a descriptor, n elements, 2 lines a cycle
  reg mv_go, mv_wr; reg [127:0] mv_d; reg [15:0] mv_row; reg [8:0] mv_n;
  wire [3:0] mv_dt = f_dt(mv_d); wire [2:0] mv_eb = f_eb(mv_dt);
  reg [31:0] mv_a; reg [3:0] mv_nl, mv_got;
  reg [10*512-1:0] mv_buf;                      // up to 10 lines of the row (512 B + misalignment)
  reg mv_busy; reg [3:0] mv_l0, mv_l1;
  reg [W*32-1:0] mv_wsrc;                       // FP32 lanes to write
  // conversion of the lanes read
  wire [W*32-1:0] mv_lanes;
  wire [10*512-1:0] mv_al = mv_buf >> (mv_a[5:0] * 8);
  genvar g;
  generate for (g = 0; g < W; g = g + 1) begin : rcv
    wire [31:0] raw = (mv_eb == 4) ? mv_al[g*32 +: 32] : (mv_eb == 2) ? {16'd0, mv_al[g*16 +: 16]} : {24'd0, mv_al[g*8 +: 8]};
    wire [31:0] y;
    xcry_ldcvt cv (.dt(mv_dt), .raw(raw), .y(y));
    assign mv_lanes[g*32 +: 32] = (g < mv_n) ? y : 32'd0;
  end endgenerate
  // conversion of the lanes to write (FP32, BF16, FP16)
  reg [10*512-1:0] wbytes; reg [639:0] wmask;
  wire [W*16-1:0] w16b, w16h;
  generate for (g = 0; g < W; g = g + 1) begin : wc
    wire [31:0] x = mv_wsrc[g*32 +: 32];
    wire [31:0] xb = (x[30:0] > 31'h7F7F0000 && x[30:23] != 8'hFF) ? {x[31], 31'h7F7F0000} : x;
    wire [31:0] q, v;
    xcry_cvt cb (.x(xb), .dt(2'd1), .q(q), .v(v));
    assign w16b[g*16 +: 16] = q[15:0];
    xcry_tofp16 ch (.x(x), .h(w16h[g*16 +: 16]));
  end endgenerate
  integer wi;
  always @* begin
    wbytes = 0; wmask = 0;
    for (wi = 0; wi < W; wi = wi + 1)
      if (wi < mv_n) begin
        if (mv_eb == 4) begin wbytes[(mv_a[5:0] + wi * 4) * 8 +: 32] = mv_wsrc[wi*32 +: 32]; wmask[mv_a[5:0] + wi * 4 +: 4] = 4'hF; end
        else begin wbytes[(mv_a[5:0] + wi * 2) * 8 +: 16] = (mv_dt == 4'd2) ? w16h[wi*16 +: 16] : w16b[wi*16 +: 16];
          wmask[mv_a[5:0] + wi * 2 +: 2] = 2'b11; end
      end
  end
  always @* begin
    m_req = 0; m_we = 0; m_addr = 0; m_wdata = 0; m_wbe = 0;
    if (mv_busy) begin
      if (mv_l0 < mv_nl) begin m_req[0] = 1; m_we[0] = mv_wr; m_addr[31:0] = (mv_a >> 6) + mv_l0;
        m_wdata[511:0] = wbytes[mv_l0 * 512 +: 512]; m_wbe[63:0] = wmask[mv_l0 * 64 +: 64]; end
      if (mv_l1 < mv_nl) begin m_req[1] = 1; m_we[1] = mv_wr; m_addr[63:32] = (mv_a >> 6) + mv_l1;
        m_wdata[1023:512] = wbytes[mv_l1 * 512 +: 512]; m_wbe[127:64] = wmask[mv_l1 * 64 +: 64]; end
    end
  end
  // ---------------- row arithmetic
  reg [15:0] t; reg [2:0] tp;                  // token, which row is being read (0 g/a, 1 b, 2 c, 3 k, 4 v, 5 q)
  reg [W*32-1:0] s0, s1; wire [31:0] dsub, dlt;
  wire [W*32-1:0] m_as, p_k, p_q, upd;
  wire [31:0] u, o;
  reg [7:0] ri; reg [1:0] rc;                  // row, cycle inside the row
  assign dlt = (sop == 3'd4) ? vv[ri*32 +: 32] : dsub;                 // RANK1: a_i; DELTA, GDN: v_i - u
  wire [W*32-1:0] m_av, gl;                    // rev E: S_i * a (lanes), lanes read * b or c
  generate for (g = 0; g < W; g = g + 1) begin : ln
    xcry_fmul_rn ma (.a(ga), .b(S[ri][g*32 +: 32]), .y(m_as[g*32 +: 32]));
    xcry_fmul_rn mv (.a(av[g*32 +: 32]), .b(S[ri][g*32 +: 32]), .y(m_av[g*32 +: 32]));
    xcry_fmul_rn mg (.a(mv_lanes[g*32 +: 32]), .b(tp == 3'd3 ? bv[g*32 +: 32] : cv[g*32 +: 32]), .y(gl[g*32 +: 32]));
    xcry_fmul_rn mk (.a(s0[g*32 +: 32]), .b(vec ? bkv[g*32 +: 32] : kv[g*32 +: 32]), .y(p_k[g*32 +: 32]));
    wire [31:0] e, f;
    xcry_fmul_rn me (.a(dlt), .b(kv[g*32 +: 32]), .y(e));
    xcry_fmul_rn mf (.a(gb), .b(e), .y(f));
    xcry_fadd_rn au (.a(s0[g*32 +: 32]), .b(f), .y(upd[g*32 +: 32]));
    xcry_fmul_rn mq (.a(s1[g*32 +: 32]), .b(qv[g*32 +: 32]), .y(p_q[g*32 +: 32]));
  end endgenerate
  xcry_fadd_rn dd (.a(vv[ri*32 +: 32]), .b({~u[31], u[30:0]}), .y(dsub));
  xcry_vsum #(.N(W)) tk (.x(p_k), .y(u));
  xcry_vsum #(.N(W)) tq (.x(p_q), .y(o));

  // ---------------- control
  reg [7:0] r;
  integer i;
  always @(posedge clk) begin
    done_v <= 1'b0; trap_v <= 1'b0;
    if (rst) begin st <= S_IDLE; qn <= 0; mv_busy <= 0; busy_cycles <= 0; loaded <= 0; sop <= 0; end
    else begin
      if (st != S_IDLE) busy_cycles <= busy_cycles + 1;
      // queue
      if (start) begin q_td[0] <= q_td[1]; q_w[0] <= q_w[1]; q_s[0] <= q_s[1]; q_op[0] <= q_op[1]; q_f[0] <= q_f[1]; q_v[0] <= q_v[1]; end
      if (ord_valid && ord_ready) begin
        i = qn - start; q_td[i] <= ord_td; q_w[i] <= ord_w; q_s[i] <= ord_s; q_op[i] <= ord_op; q_f[i] <= ord_f; q_v[i] <= ord_var;
      end
      qn <= qn + (ord_valid && ord_ready) - start;
      // row mover
      mv_go <= 1'b0;
      if (mv_busy) begin
        if (m_gnt[0]) mv_l0 <= mv_l0 + 2;
        if (m_gnt[1]) mv_l1 <= mv_l1 + 2;
        if (!mv_wr) begin
          if (m_rvalid[0]) mv_buf[(mv_l0 - 2) * 512 +: 512] <= m_rdata[511:0];
          if (m_rvalid[1]) mv_buf[(mv_l1 - 2) * 512 +: 512] <= m_rdata[1023:512];
        end
        mv_got <= mv_got + m_rvalid[0] + m_rvalid[1];
        if (mv_wr ? ((mv_l0 + (m_gnt[0] ? 2 : 0) >= mv_nl) && (mv_l1 + (m_gnt[1] ? 2 : 0) >= mv_nl))
                  : (mv_got + m_rvalid[0] + m_rvalid[1] >= mv_nl)) begin mv_busy <= 1'b0; mv_go <= 1'b1; end
      end
      case (st)
        S_IDLE: if (start) begin
`ifdef DBG
          $display("%0t STU start TS=%h TK=%h TG=%h", $time, q_td[0][127:0], q_td[0][255:128], q_td[0][767:640]);
`endif
          os <= q_s[0]; sop <= q_op[0]; mv_busy <= 1'b0; r <= 0; t <= 0; ri <= 0; rc <= 0; tp <= 0;
          vec <= q_op[0] == 3'd0 && q_v[0];
          TA <= q_td[0][127:0]; TB <= q_td[0][255:128]; TR <= q_td[0][383:256];
          if (q_op[0] == 3'd0) begin
            {TG, TO, TQ, TV, TK, TS} <= q_td[0]; TW <= q_td[0][127:0]; loaded <= 1'b0; st <= S_LDS;
          end else if (q_op[0] == 3'd1) begin TS <= q_td[0][127:0]; st <= S_LDS; end
          else if (!loaded) begin trap_v <= 1'b1; trap_code <= 8'h05; end   // op without STU.LD
          else if (q_op[0] == 3'd7 && f_rows(q_td[0][127:0]) * f_cols(q_td[0][127:0]) != dk) begin
            trap_v <= 1'b1; trap_code <= 8'h05; end                          // STU.DSCALE: a needs dk values
          else case (q_op[0])
            3'd2: begin TW <= q_td[0][127:0]; st <= S_STS; mv_wsrc <= S[0]; wr_row(q_td[0][127:0], 0, dk); end
            3'd3: begin ga <= q_f[0]; st <= S_SC; end
            3'd4: begin gb <= q_f[0]; st <= S_SV; rd_row(q_td[0][127:0], 0, dv); end
            3'd5: begin gb <= q_f[0]; st <= S_SV; rd_row(q_td[0][127:0], 0, dk); end
            3'd7: begin st <= S_SV; rd_row(q_td[0][127:0], 0, dk); end    // STU.DSCALE (rev E)
            default: begin st <= S_SV; rd_row(q_td[0][127:0], 0, dk); end
          endcase
        end
        S_LDS: begin                             // S rows into the unit
          if (!mv_busy && !mv_go) begin
            if (f_rows(TS) > W || f_cols(TS) > W || sop == 3'd0 && (f_rows(TV) != f_rows(TK) || f_cols(TV) != f_rows(TS) ||
                f_cols(TK) != f_cols(TS) || f_cols(TQ) != f_cols(TS) || vec && f_cols(TG) != 2 * f_cols(TS) + f_rows(TS))) begin
              trap_v <= 1'b1; trap_code <= 8'h05; st <= S_IDLE;
            end else rd_row(TS, r, dk);
          end
          if (mv_go) begin
`ifdef DBG
            if (r < 2) $display("%0t STU S[%0d] %h %h a=%h nl=%0d", $time, r, mv_lanes[31:0], mv_lanes[4095:4064], mv_a, mv_nl);
`endif
            S[r] <= mv_lanes;
            if (r + 1 < dv) begin r <= r + 1; rd_row(TS, r + 1, dk); end
            else if (sop != 3'd0) begin st <= S_IDLE; loaded <= 1'b1; end     // STU.LD
            else begin st <= S_TOK; tp <= 0; if (vec) rd_rowc(TG, t, 0, dk); else rd_row(TG, t, 2); end
          end
        end
        S_TOK: if (mv_go) begin                  // g[t], k[t], v[t], q[t]
          case (tp)
            3'd0: if (vec) begin av <= mv_lanes; gb <= 32'h3F800000; rd_rowc(TG, t, dk, dk); end
                  else begin ga <= mv_lanes[31:0]; gb <= mv_lanes[63:32]; rd_row(TK, t, dk); end
            3'd1: begin bv <= mv_lanes; rd_rowc(TG, t, 2 * dk, dv); end              // rev E: b, then c
            3'd2: begin cv <= mv_lanes; rd_row(TK, t, dk); end
            3'd3: begin kv <= mv_lanes; bkv <= gl; rd_row(TV, t, dv); end             // k, b * k
            3'd4: begin vv <= vec ? gl : mv_lanes; rd_row(TQ, t, dk); end             // v or c * v
            default: begin qv <= mv_lanes; st <= S_ROW; ri <= 0; rc <= 0; end
          endcase
          tp <= (tp == 3'd0 && !vec) ? 3'd3 : tp + 1;
        end
        S_ROW: begin
          case (rc)
            2'd0: begin s0 <= vec ? m_av : m_as; rc <= 1; end
            2'd1: begin s1 <= upd; S[ri] <= upd; rc <= 2; end
            default: begin
              ov[ri*32 +: 32] <= o; rc <= 0;
              if (ri + 1 < dv) ri <= ri + 1;
              else begin st <= S_OUT; wr_row(TO, t, dv); mv_wsrc <= ov; mv_wsrc[ri*32 +: 32] <= o; end
            end
          endcase
        end
        S_OUT: if (mv_go) begin
          if (sop != 3'd0) st <= S_IDLE;                                     // STU.QRY
          else if (t + 1 < T) begin t <= t + 1; st <= S_TOK; tp <= 0;
            if (vec) rd_rowc(TG, t + 1, 0, dk); else rd_row(TG, t + 1, 2); end
          else begin st <= S_STS; r <= 0; mv_wsrc <= S[0]; wr_row(TW, 0, dk); end
        end
        S_STS: if (mv_go) begin
          if (r + 1 < dv) begin r <= r + 1; mv_wsrc <= S[r + 1]; wr_row(TW, r + 1, dk); end
          else begin st <= S_IDLE; done_v <= os != 0; done_s <= os; end
        end
        // ---- synchronous ops (task 68)
        S_SC: begin                              // STU.SCALE: S_i = f * S_i, a row a cycle
          S[ri] <= m_as;
          if (ri + 1 < dv) ri <= ri + 1; else st <= S_IDLE;
        end
        S_SV: if (mv_go) begin                   // vectors: RANK1 a, b; DELTA k, v; QRY q (1 x n descriptors)
          tp <= tp + 1;
          case (sop)
            3'd7: begin av <= mv_lanes; st <= S_DS; ri <= 0; end                   // STU.DSCALE
            3'd4: if (tp == 0) begin vv <= mv_lanes; rd_row(TB, 0, dk); end else begin kv <= mv_lanes; st <= S_RW; end
            3'd5: if (tp == 0) begin kv <= mv_lanes; rd_row(TB, 0, dv); end else begin vv <= mv_lanes; st <= S_RW; end
            default: begin qv <= mv_lanes; st <= S_RW; end
          endcase
        end
        S_RW: begin                              // per row: RANK1 / DELTA update (2 cycles), QRY dot product (2)
          if (rc == 0) begin s0 <= S[ri]; s1 <= S[ri]; rc <= 1; end
          else begin
            rc <= 0;
            if (sop == 3'd6) ov[ri*32 +: 32] <= o; else S[ri] <= upd;
            if (ri + 1 < dv) ri <= ri + 1;
            else if (sop == 3'd6) begin st <= S_OUT; wr_row(TR, 0, dv); mv_wsrc <= ov; mv_wsrc[ri*32 +: 32] <= o; end
            else st <= S_IDLE;
          end
        end
        S_DS: begin                              // STU.DSCALE (rev E): S_i = S_i * a, a row a cycle
          S[ri] <= m_av;
          if (ri + 1 < dv) ri <= ri + 1; else st <= S_IDLE;
        end
        default: st <= S_IDLE;
      endcase
    end
  end
  // start a row transfer (called from the clocked block)
  task rd_row(input [127:0] d, input [15:0] row, input [7:0] n);
    reg [31:0] a; begin
      a = f_base(d) + row * f_str(d);
      mv_busy <= 1'b1; mv_wr <= 1'b0; mv_d <= d; mv_row <= row; mv_n <= n; mv_a <= a;
      mv_nl <= ((a & 63) + n * f_eb(f_dt(d)) + 63) >> 6; mv_l0 <= 0; mv_l1 <= 1; mv_got <= 0;
    end
  endtask
  task rd_rowc(input [127:0] d, input [15:0] row, input [8:0] col, input [8:0] n);   // rev E: from column col
    reg [31:0] a; begin
      a = f_base(d) + row * f_str(d) + col * f_eb(f_dt(d));
      mv_busy <= 1'b1; mv_wr <= 1'b0; mv_d <= d; mv_row <= row; mv_n <= n; mv_a <= a;
      mv_nl <= ((a & 63) + n * f_eb(f_dt(d)) + 63) >> 6; mv_l0 <= 0; mv_l1 <= 1; mv_got <= 0;
    end
  endtask
  task wr_row(input [127:0] d, input [15:0] row, input [7:0] n);
    reg [31:0] a; begin
      a = f_base(d) + row * f_str(d);
      mv_busy <= 1'b1; mv_wr <= 1'b1; mv_d <= d; mv_row <= row; mv_n <= n; mv_a <= a;
      mv_nl <= ((a & 63) + n * f_eb(f_dt(d)) + 63) >> 6; mv_l0 <= 0; mv_l1 <= 1; mv_got <= 0;
    end
  endtask
endmodule

// pairwise sum of N FP32 values (adjacent pairs, log2 N levels)
module xcry_vsum #(parameter N = 128) (input [N*32-1:0] x, output [31:0] y);
  generate
    if (N == 1) begin : one
      assign y = x[31:0];
    end else begin : two
      wire [31:0] a, b;
      xcry_vsum #(.N(N / 2)) lo (.x(x[N/2*32-1:0]), .y(a));
      xcry_vsum #(.N(N / 2)) hi (.x(x[N*32-1:N/2*32]), .y(b));
      xcry_fadd_rn s (.a(a), .b(b), .y(y));
    end
  endgenerate
endmodule
