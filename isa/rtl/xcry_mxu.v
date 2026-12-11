// Xcry 0.3.7 RTL (task 20b): control of one MX unit (MX0 or MX1) around xcry_mx (SKEW = 1) and xcry_drain.
//
// Orders come from the tile issue logic with their descriptors captured at issue (td = 128 bits in the TD.LD
// layout: base[39:0] rows[55:40] cols[71:56] stride[95:72] dt[99:96] layout[103:100] scaleoff[127:104]).
// As in xcrysim there are two in-order queues: the main queue (LDW, SWAP, MM, MMZ, ZERO) and the drain queue
// (CFG, ST, RSCALE). A queue head starts when its engine is free, the accumulator interlock allows it and its
// semaphore w is granted by the tile (sw_want / sw_grant). Engines run side by side:
//   LD  MX.LDW: FP8 (layout N, K x C, one 64-byte line per row) or MXFP4 (layout T, D-013: C lines of K / 2
//       bytes, scale table first, then a 64 x 64-byte transpose buffer). Writes cell row k of all columns.
//   FD  MX.MM / MX.MMZ: one activation row per cycle from SRAM port A (FP4: row scales preloaded).
//   DR  MX.ST through xcry_drain (bias / colscale / stat prefetched), MX.RSCALE; port D.
//   ZR  MX.ZERO, one accumulator row per cycle.
// Accumulator interlock (xcrysim machine._acc_blocked): spans are 64-row tiles of acc0 / acc1. MX.MM after
// MX.MM / MX.MMZ streams; anything else waits for older orders on overlapping tiles, across both queues
// (6-bit order sequence numbers), and for MX.MM still in the array (pending-done FIFO).
// Prototype rules (trap SHAPE / ALIGN otherwise, see README): FP8 or MXFP4 operands only, both MX.MM operands of
// one kind (D-010: 16-bit operands are split by the compiler); a row of an MX operand lies in one 64-byte line;
// stat tables are FP32 x 4 with stride 16; online softmax needs cols = 64.
module xcry_mxu #(parameter N = 64, parameter QD = 8, parameter PD = 8) (
  input clk, input rst,
  input ord_valid, output ord_ready, input [2:0] ord_op, input [2:0] ord_acc, input [127:0] ord_td,
  input [31:0] ord_x, input [31:0] ord_f, input [127:0] ord_tdb, input [127:0] ord_tdc, input [127:0] ord_tdd,
  input [3:0] ord_w, input [4:0] ord_s,
  output [1:0] sw_want, output [7:0] sw_sem, input [1:0] sw_grant,
  output reg [4:0] done_v, output reg [24:0] done_s,
  output reg trap_v, output reg [7:0] trap_code,
  // SRAM ports: 0 = A (activations), 1 = W (weights), 2 = D (drain); line address, reads return next cycle
  // ports: 0 A (MM rows), 1 W (LDW), 2 D (drain prefetch, output, stat), 3 E (second output line, D-017: 128 B a cycle)
  output reg [3:0] m_req, output reg [3:0] m_we, output reg [127:0] m_addr, output reg [2047:0] m_wdata,
  output reg [255:0] m_wbe, input [3:0] m_gnt, input [3:0] m_rvalid, input [2047:0] m_rdata,
  output busy,
  output [63:0] st_busy_cycles
);
  localparam OP_CFG = 3'd0, OP_LDW = 3'd1, OP_SWAP = 3'd2, OP_MM = 3'd3, OP_ZERO = 3'd4, OP_ST = 3'd5,
             OP_RS = 3'd6, OP_MMZ = 3'd7;
  localparam DT_FP32 = 4'd0, DT_BF16 = 4'd1, DT_FP8 = 4'd3, DT_FP4 = 4'd5;
  localparam T_RANGE = 8'h02, T_ALIGN = 8'h04, T_SHAPE = 8'h05;
  localparam LAT = 2 * N + 6;                // last row received -> last result written (measured, see cosim)

  function [39:0] f_base(input [127:0] d);  f_base = d[39:0];    endfunction
  function [15:0] f_rows(input [127:0] d);  f_rows = d[55:40];   endfunction
  function [15:0] f_cols(input [127:0] d);  f_cols = d[71:56];   endfunction
  function [23:0] f_str(input [127:0] d);   f_str = d[95:72];    endfunction
  function [3:0]  f_dt(input [127:0] d);    f_dt = d[99:96];     endfunction
  function [3:0]  f_lay(input [127:0] d);   f_lay = d[103:100];  endfunction
  function [39:0] f_soff(input [127:0] d);  f_soff = {{16{d[127]}}, d[127:104]}; endfunction
  function [7:0] span(input [2:0] op, input [2:0] acc, input [15:0] rows);
    reg [9:0] lo, hi; integer t;
    begin
      span = 8'd0;
      lo = {2'b0, acc[2:1], 6'd0};
      hi = (op == OP_ZERO) ? 10'd256 : lo + rows;
      if (op == OP_MM || op == OP_MMZ || op == OP_ZERO || op == OP_ST || op == OP_RS)
        for (t = 0; t < 4; t = t + 1)
          if (hi > t * 64 && lo < (t + 1) * 64 && hi > lo) span[acc[0] * 4 + t] = 1'b1;
    end
  endfunction
  function older(input [5:0] a, input [5:0] b);   // a issued before b
    reg [5:0] d; begin d = b - a; older = d != 0 && d < 6'd32; end
  endfunction

  // ================= queues
  reg [2:0] mq_op [0:QD-1]; reg [2:0] mq_acc [0:QD-1]; reg [127:0] mq_td [0:QD-1];
  reg [3:0] mq_w [0:QD-1]; reg [4:0] mq_s [0:QD-1]; reg [5:0] mq_seq [0:QD-1]; reg [7:0] mq_sp [0:QD-1];
  reg [2:0] dq_op [0:QD-1]; reg [2:0] dq_acc [0:QD-1]; reg [127:0] dq_td [0:QD-1];
  reg [31:0] dq_x [0:QD-1]; reg [31:0] dq_f [0:QD-1];
  reg [127:0] dq_tb [0:QD-1]; reg [127:0] dq_tc [0:QD-1]; reg [127:0] dq_tdd [0:QD-1];
  reg [3:0] dq_w [0:QD-1]; reg [4:0] dq_s [0:QD-1]; reg [5:0] dq_seq [0:QD-1]; reg [7:0] dq_sp [0:QD-1];
  reg [4:0] mq_n, dq_n; reg [5:0] seq;
  wire to_drain = ord_op == OP_CFG || ord_op == OP_ST || ord_op == OP_RS;
  assign ord_ready = to_drain ? dq_n < QD : mq_n < QD;
  wire push_m = ord_valid && ord_ready && !to_drain, push_d = ord_valid && ord_ready && to_drain;

  // ================= engine state (declared early for the interlock)
  reg ld_busy, fd_busy, dr_busy, zr_busy, dr_rs;
  reg [7:0] fd_sp, dr_sp, zr_sp;
  reg [3:0] shadow_dt, active_dt;
  reg [PD-1:0] pd_v; reg [7:0] pd_cnt [0:PD-1]; reg [4:0] pd_s [0:PD-1]; reg [7:0] pd_sp [0:PD-1];
  reg [7:0] tile_busy; integer ii;
  always @* begin
    tile_busy = fd_busy ? fd_sp : 8'd0;
    for (ii = 0; ii < PD; ii = ii + 1) if (pd_v[ii]) tile_busy = tile_busy | pd_sp[ii];
  end
  wire pd_full = &pd_v;

  // ================= head conditions
  reg mh_block, dh_block; integer qi;
  always @* begin
    mh_block = 1'b0;
    for (qi = 0; qi < QD; qi = qi + 1)
      if (qi < dq_n && (dq_op[qi] == OP_ST || dq_op[qi] == OP_RS) && older(dq_seq[qi], mq_seq[0]) && |(dq_sp[qi] & mq_sp[0]))
        mh_block = 1'b1;
    if (dr_busy && |(dr_sp & mq_sp[0])) mh_block = 1'b1;
    if (zr_busy && |(zr_sp & mq_sp[0])) mh_block = 1'b1;
    if (mq_op[0] != OP_MM && |(tile_busy & mq_sp[0])) mh_block = 1'b1;
    dh_block = 1'b0;
    for (qi = 0; qi < QD; qi = qi + 1)
      if (qi < mq_n && (mq_op[qi] == OP_MM || mq_op[qi] == OP_MMZ || mq_op[qi] == OP_ZERO) &&
          older(mq_seq[qi], dq_seq[0]) && |(mq_sp[qi] & dq_sp[0]))
        dh_block = 1'b1;
    if (|(tile_busy & dq_sp[0])) dh_block = 1'b1;
    if (zr_busy && |(zr_sp & dq_sp[0])) dh_block = 1'b1;
  end
  reg m_ok, d_ok;
  always @* begin
    case (mq_op[0])
      OP_LDW: m_ok = !ld_busy;
      OP_SWAP: m_ok = !ld_busy && !fd_busy;
      OP_MM, OP_MMZ: m_ok = !fd_busy && !pd_full && !mh_block;
      OP_ZERO: m_ok = !fd_busy && !zr_busy && !(dr_busy && dr_rs) && !mh_block;
      default: m_ok = 1'b1;
    endcase
    case (dq_op[0])
      OP_ST: d_ok = !dr_busy && !dh_block;
      OP_RS: d_ok = !dr_busy && !zr_busy && !dh_block;
      default: d_ok = 1'b1;
    endcase
  end
  assign sw_want = {dq_n != 0 && d_ok, mq_n != 0 && m_ok};
  assign sw_sem = {dq_w[0], mq_w[0]};
  wire start_m = sw_want[0] && sw_grant[0], start_d = sw_want[1] && sw_grant[1];
  wire [2:0] hm_op = mq_op[0], hd_op = dq_op[0];
  wire [127:0] hm_td = mq_td[0], hd_td = dq_td[0];

  // ================= the array and the epilogue
  reg a_valid, a_z, a_acc, x_swap, x_mode, w_valid, w_fp4, r_valid, r_acc, r_zero, st_valid, st_acc;
  reg [N*16-1:0] a_row, w_row; reg [7:0] a_idx, a_off, r_row, st_row; reg [6:0] w_krow;
  reg [N/16*8-1:0] a_scl; reg [N*8-1:0] w_gmax; reg [31:0] r_alpha;
  wire a_ready, st_ov; wire [N*32-1:0] st_data;
  xcry_mx #(.N(N), .BF16(0), .FP4X2(2), .SKEW(1)) mx (.clk(clk), .rst(rst), .mode_bf16(1'b0),
    .mode_fp4(x_mode), .w_scl({(N/16*8){1'b0}}), .w_gmax(w_gmax), .a_scl(a_scl), .w_valid(w_valid), .w_first(1'b0),
    .w_row(w_row), .w_swap(x_swap), .w_krow(w_krow), .w_fp4(w_fp4), .r_valid(r_valid), .r_acc(r_acc),
    .r_row(r_row), .r_alpha(r_alpha), .r_zero(r_zero), .a_valid(a_valid), .a_row(a_row), .a_rowidx(a_idx),
    .a_acc(a_acc), .a_off(a_off), .a_z(a_z), .a_ready(a_ready), .st_valid(st_valid), .st_acc(st_acc),
    .st_row(st_row), .st_data(st_data), .st_out_valid(st_ov));

  // configuration captured by MX.CFG
  reg [31:0] c_x, c_f; reg [127:0] c_tb, c_tc, c_td;
  reg [31:0] e_scale; reg e_bias, e_cs; reg [1:0] e_mask, e_rowop, e_act, e_odt; reg e_resid;
  reg [N*32-1:0] e_brow, e_crow;
  // the drain takes the accumulator row in the cycle the port returns it (st_ov), with its row index and stat
  wire e_in = st_ov; wire [7:0] e_r = dr_e1[7:0];
  wire [127:0] e_stat_in = dr_stb >> (((dr_sbase & 63) + dr_e1 * 16) * 8);
  wire dro_v; wire [N*32-1:0] dro_row; wire [127:0] dro_stat; wire [7:0] dro_r;
  // D-016 (task 75): a slow row (OSM, NORM, SiLU, GELU) takes 2 drain cycles (32 shared exp / 1/x lanes)
  wire e_slow = e_rowop == 2'd1 || e_rowop == 2'd2 || e_act == 2'd1 || e_act == 2'd2;
  reg dr_gap;
  // task 57: MX.ZERO in one cycle: a clear bit per accumulator row (acc * 256 + row). The next MX.MM row on a
  // cleared row is fed with the overwrite flag (as MMZ) and clears the bit; MX.ST reads a cleared row as 0.
  reg [511:0] zb; reg stz, stz_d;
  xcry_drain #(.N(N)) dr (.clk(clk), .in_valid(e_in), .in_row(stz_d ? {(N*32){1'b0}} : st_data), .in_r(e_r), .scale(e_scale),
    .bias_en(e_bias), .bias(e_brow), .cs_en(e_cs), .colscale(e_crow), .mask(e_mask), .rowop(e_rowop),
    .act(e_act), .resid(e_resid), .odt(e_odt), .stat_in(e_stat_in), .out_valid(dro_v), .out_row(dro_row),
    .stat_out(dro_stat), .out_r(dro_r));

  // ================= LD engine (MX.LDW)
  reg [127:0] ld_td; reg [4:0] ld_s; reg ld_f4, ld_t8; reg [1:0] ld_ph; reg [7:0] ld_k, ld_kr; reg [5:0] ld_sh;
  reg [7:0] ld_ns;                            // FP4 scale lines
  reg [5*512-1:0] ld_sb;                      // FP4 scale table (<= 256 bytes, any alignment)
  reg [511:0] ld_tb [0:N-1];                  // FP4 transpose buffer: stored row j (= weight column j)
  wire [15:0] ld_K = f_rows(ld_td), ld_C = f_cols(ld_td);
  wire [39:0] ld_sa = f_base(ld_td) + f_soff(ld_td);
  wire [39:0] ld_ra = f_base(ld_td) + ld_k * f_str(ld_td);           // FP8: row k, FP4: stored row (column) k
  wire [15:0] ld_rb = ld_f4 ? ld_K / 2 : ld_t8 ? ld_K : ld_C;       // bytes per stored row
  wire ld_tr = ld_f4 || ld_t8;                // stored rows are weight columns (layout T)
  integer jj, kb;
  reg [7:0] gm, sc;
  always @* begin                             // FP4: per column maximum of its K / 32 scales
    gm = 0; sc = 0;   // temporaries: no latch (20m lint)
    w_gmax = {(N*8){1'b0}};
    for (jj = 0; jj < N; jj = jj + 1) begin
      gm = 8'd0;
      for (kb = 0; kb < 4; kb = kb + 1)
        if (kb < ld_K / 32 && jj < ld_C) begin
          sc = ld_sb[(ld_sa[5:0] + jj * (ld_K / 32) + kb) * 8 +: 8];
          if (sc > gm) gm = sc;
        end
      w_gmax[jj*8 +: 8] = gm;
    end
  end

  // ================= FD engine (MX.MM / MX.MMZ)
  reg [127:0] fd_td; reg [4:0] fd_s; reg fd_f4, fd_z, fd_ph; reg [2:0] fd_acc; reg [8:0] fd_m, fd_mr;
  reg [5:0] fd_sh; reg [7:0] fd_ns, fd_nr; reg [17*512-1:0] fd_sb;
  wire [15:0] fd_M = f_rows(fd_td), fd_K = f_cols(fd_td);
  wire [39:0] fd_sa = f_base(fd_td) + f_soff(fd_td);
  wire [39:0] fd_ra = f_base(fd_td) + fd_m * f_str(fd_td);
  wire [15:0] fd_rb = fd_f4 ? fd_K / 2 : fd_K;

  // ================= DR engine (MX.ST, MX.RSCALE)
  reg [127:0] dr_td, dr_tb, dr_tc, dr_tdd; reg [4:0] dr_s; reg [2:0] dr_acc; reg [2:0] dr_ph;
  reg [7:0] dr_i, dr_n;                       // prefetch line index / count
  reg [5*512-1:0] dr_bb, dr_cb;               // bias, colscale (FP32 x cols, any alignment)
  reg [65*512-1:0] dr_stb;                    // stat rows (16 bytes each, contiguous)
  reg [8:0] dr_r, dr_inf, dr_w;               // rows issued to the drain, rows written
  reg [2047:0] fq_d [0:3]; reg [7:0] fq_r [0:3]; reg [2:0] fq_n; reg [2:0] dr_li;
  reg [8:0] dr_e0, dr_e1, dr_e2;              // row index at st_valid, st_ov (drain in), drain out
  reg [7:0] dr_rc;                            // prefetch lines received
  wire [15:0] dr_M = f_rows(dr_td), dr_C = f_cols(dr_td);
  wire [39:0] dr_sbase = f_base(dr_tc);
  wire [3:0] dr_odt_dt = f_dt(dr_td);
  wire [7:0] dr_eb = dr_odt_dt == DT_FP32 ? 8'd4 : dr_odt_dt == DT_BF16 ? 8'd2 : 8'd1;
  wire [15:0] dr_nb = dr_C * dr_eb;           // output bytes per row
  wire [39:0] dr_wa = f_base(dr_td) + fq_r[0] * f_str(dr_td);
  wire [8:0] dr_wl = (dr_wa[5:0] + dr_nb + 63) / 64;   // lines of the head row
  wire dr_e2nd = m_req[3] && m_gnt[3];                  // second line written this cycle (D-017)
  // ZR engine
  reg [8:0] zr_r; reg [4:0] zr_s; reg zr_a;

  // byte helpers
  reg [2559:0] wr_ext, wr_msk;
  always @* begin
    wr_ext = {512'd0, fq_d[0]} << (dr_wa[5:0] * 8);
    wr_msk = ((({2560{1'b0}} | 1'b1) << dr_nb) - 1) << dr_wa[5:0];
  end
  wire [39:0] dr_soff = (dr_sbase[5:0]);

  // pending MX.MM completions
  integer pi;

  // ================= SRAM requests
  always @* begin
    m_req = 4'b0; m_we = 4'b0; m_addr = 128'd0; m_wdata = 2048'd0; m_wbe = 256'd0;
    // port A: MM rows / FP4 scales
    if (fd_busy) begin
      if (fd_ph == 1'b0 && fd_nr < fd_ns) begin m_req[0] = 1'b1; m_addr[31:0] = (fd_sa >> 6) + fd_nr; end
      else if (fd_ph == 1'b1 && fd_m < fd_M) begin m_req[0] = 1'b1; m_addr[31:0] = fd_ra >> 6; end
    end
    // port W: LDW rows / FP4 scales
    if (ld_busy) begin
      if (ld_f4 && ld_ph == 2'd0 && ld_k < ld_ns) begin m_req[1] = 1'b1; m_addr[63:32] = (ld_sa >> 6) + ld_k; end
      else if (ld_ph == 2'd1 && ld_k < (ld_tr ? ld_C : ld_K)) begin m_req[1] = 1'b1; m_addr[63:32] = ld_ra >> 6; end
    end
    // port D: prefetch (bias, colscale, stat), output rows, stat write-back
    if (dr_busy) begin
      case (dr_ph)
        3'd0: if (dr_i < dr_n) begin m_req[2] = 1'b1; m_addr[95:64] = (f_base(dr_tb) >> 6) + dr_i; end
        3'd1: if (dr_i < dr_n) begin m_req[2] = 1'b1; m_addr[95:64] = (f_base(dr_tdd) >> 6) + dr_i; end
        3'd2: if (dr_i < dr_n) begin m_req[2] = 1'b1; m_addr[95:64] = (dr_sbase >> 6) + dr_i; end
        3'd3: if (!dr_rs && fq_n != 0) begin
          m_req[2] = 1'b1; m_we[2] = 1'b1; m_addr[95:64] = (dr_wa >> 6) + dr_li;
          m_wdata[1535:1024] = wr_ext[dr_li*512 +: 512]; m_wbe[191:128] = wr_msk[dr_li*64 +: 64];
          if (dr_li + 1 < dr_wl) begin                  // D-017: the next line of the row on port E
            m_req[3] = 1'b1; m_we[3] = 1'b1; m_addr[127:96] = (dr_wa >> 6) + dr_li + 1;
            m_wdata[2047:1536] = wr_ext[(dr_li + 1)*512 +: 512]; m_wbe[255:192] = wr_msk[(dr_li + 1)*64 +: 64];
          end
        end
        3'd4: if (dr_i < dr_n) begin
          m_req[2] = 1'b1; m_we[2] = 1'b1; m_addr[95:64] = (dr_sbase >> 6) + dr_i;
          m_wdata[1535:1024] = dr_stb[dr_i*512 +: 512];
          m_wbe[191:128] = ((((65*64)'(1)) << (dr_M * 16)) - 1) << dr_sbase[5:0] >> (dr_i * 64);
        end
        default: ;
      endcase
    end
  end

  // ================= sequential logic
  integer q, c, g;
  reg [5:0] sh_q; reg [8:0] m_q; reg [511:0] lnw; reg [15:0] rb;
  reg [63:0] stc;
  assign st_busy_cycles = stc;
  assign busy = mq_n != 0 || dq_n != 0 || ld_busy || fd_busy || dr_busy || zr_busy || |pd_v;
  always @(posedge clk) begin
    done_v <= 5'b0; trap_v <= 1'b0;
    a_valid <= 1'b0; w_valid <= 1'b0; x_swap <= 1'b0; r_valid <= 1'b0; st_valid <= 1'b0;
    stz_d <= stz;
    if (rst) begin
      mq_n <= 0; dq_n <= 0; seq <= 0; ld_busy <= 0; fd_busy <= 0; dr_busy <= 0; zr_busy <= 0; pd_v <= 0; zb <= 0;
      shadow_dt <= DT_FP8; active_dt <= DT_FP8; c_x <= 0; c_f <= 32'h3F800000; stc <= 0;
    end else begin
      if (dr_busy) stc <= stc + 1;
      // ---------- queue push / pop
      if (start_m) begin
        for (q = 0; q < QD - 1; q = q + 1) begin
          mq_op[q] <= mq_op[q+1]; mq_acc[q] <= mq_acc[q+1]; mq_td[q] <= mq_td[q+1]; mq_w[q] <= mq_w[q+1];
          mq_s[q] <= mq_s[q+1]; mq_seq[q] <= mq_seq[q+1]; mq_sp[q] <= mq_sp[q+1];
        end
      end
      if (push_m) begin
        q = mq_n - start_m;
        mq_op[q] <= ord_op; mq_acc[q] <= ord_acc; mq_td[q] <= ord_td; mq_w[q] <= ord_w; mq_s[q] <= ord_s;
        mq_seq[q] <= seq; mq_sp[q] <= span(ord_op, ord_acc, f_rows(ord_td));
      end
      mq_n <= mq_n + push_m - start_m;
      if (start_d) begin
        for (q = 0; q < QD - 1; q = q + 1) begin
          dq_op[q] <= dq_op[q+1]; dq_acc[q] <= dq_acc[q+1]; dq_td[q] <= dq_td[q+1]; dq_x[q] <= dq_x[q+1];
          dq_f[q] <= dq_f[q+1]; dq_tb[q] <= dq_tb[q+1]; dq_tc[q] <= dq_tc[q+1]; dq_tdd[q] <= dq_tdd[q+1];
          dq_w[q] <= dq_w[q+1]; dq_s[q] <= dq_s[q+1]; dq_seq[q] <= dq_seq[q+1]; dq_sp[q] <= dq_sp[q+1];
        end
      end
      if (push_d) begin
        q = dq_n - start_d;
        dq_op[q] <= ord_op; dq_acc[q] <= ord_acc; dq_td[q] <= ord_td; dq_x[q] <= ord_x; dq_f[q] <= ord_f;
        dq_tb[q] <= ord_tdb; dq_tc[q] <= ord_tdc; dq_tdd[q] <= ord_tdd; dq_w[q] <= ord_w; dq_s[q] <= ord_s;
        dq_seq[q] <= seq; dq_sp[q] <= span(ord_op, ord_acc, f_rows(ord_td));
      end
      dq_n <= dq_n + push_d - start_d;
      if (push_m || push_d) seq <= seq + 1;

      // ---------- main queue head starts
      if (start_m) begin
        case (hm_op)
          OP_LDW: begin
            ld_td <= hm_td; ld_s <= mq_s[0]; ld_k <= 0; ld_kr <= 0;
            if (f_dt(hm_td) == DT_FP4 && hm_td[100] && f_rows(hm_td) <= 2 * N && f_cols(hm_td) <= N &&
                f_rows(hm_td) % 32 == 0) begin
              ld_f4 <= 1'b1; ld_t8 <= 1'b0; ld_ph <= 2'd0; ld_busy <= 1'b1;
              ld_ns <= (((f_base(hm_td) + f_soff(hm_td)) & 63) + f_rows(hm_td) * f_cols(hm_td) / 32 + 63) / 64;
            end else if (f_dt(hm_td) == DT_FP8 && f_rows(hm_td) <= N && f_cols(hm_td) <= N) begin
              ld_f4 <= 1'b0; ld_t8 <= hm_td[100]; ld_ph <= 2'd1; ld_busy <= 1'b1;   // 20i: FP8 layout T too
            end else begin trap_v <= 1'b1; trap_code <= T_SHAPE; end
          end
          OP_SWAP: begin
            x_swap <= 1'b1; x_mode <= shadow_dt == DT_FP4; active_dt <= shadow_dt; shadow_dt <= active_dt;
            done_v[0] <= mq_s[0] != 0; done_s[4:0] <= mq_s[0];
          end
          OP_MM, OP_MMZ: begin
            fd_td <= hm_td; fd_s <= mq_s[0]; fd_acc <= mq_acc[0]; fd_z <= hm_op == OP_MMZ; fd_sp <= mq_sp[0];
            fd_m <= 0; fd_mr <= 0; fd_nr <= 0;
            if ((f_dt(hm_td) == DT_FP8 && active_dt == DT_FP8 && f_cols(hm_td) <= N) ||
                (f_dt(hm_td) == DT_FP4 && active_dt == DT_FP4 && f_cols(hm_td) <= 2 * N && f_cols(hm_td) % 32 == 0)) begin
              if (hm_td[100] || f_rows(hm_td) + {mq_acc[0][2:1], 6'd0} > 256) begin
                trap_v <= 1'b1; trap_code <= T_SHAPE;
              end else begin
                fd_busy <= 1'b1; fd_f4 <= f_dt(hm_td) == DT_FP4; fd_ph <= f_dt(hm_td) != DT_FP4;
                fd_ns <= (((f_base(hm_td) + f_soff(hm_td)) & 63) + f_rows(hm_td) * (f_cols(hm_td) / 32) + 63) / 64;
              end
            end else begin trap_v <= 1'b1; trap_code <= T_SHAPE; end
          end
          OP_ZERO: begin                                       // task 57: one cycle
            for (c = 0; c < 256; c = c + 1) if (c >= {mq_acc[0][2:1], 6'd0}) zb[{mq_acc[0][0], 8'd0} + c] <= 1'b1;
            done_v[2] <= mq_s[0] != 0; done_s[14:10] <= mq_s[0];
          end
          default: ;
        endcase
      end
      // ---------- drain queue head starts
      if (start_d) begin
        case (hd_op)
          OP_CFG: begin
            c_x <= dq_x[0]; c_f <= dq_f[0]; c_tb <= dq_tb[0]; c_tc <= dq_tc[0]; c_td <= dq_tdd[0];
            done_v[4] <= dq_s[0] != 0; done_s[24:20] <= dq_s[0];
          end
          OP_ST, OP_RS: begin
            dr_td <= hd_td; dr_s <= dq_s[0]; dr_acc <= dq_acc[0]; dr_sp <= dq_sp[0]; dr_rs <= hd_op == OP_RS;
            dr_tb <= c_tb; dr_tdd <= c_td; dr_tc <= (hd_op == OP_RS) ? hd_td : c_tc;
            e_scale <= c_x[6] ? c_f : 32'h3F800000; e_bias <= c_x[2]; e_cs <= c_x[12]; e_mask <= c_x[17:16];
            e_rowop <= c_x[8:7]; e_act <= c_x[1:0]; e_resid <= c_x[18];
            dr_r <= 0; dr_inf <= 0; dr_w <= 0; fq_n <= 0; dr_li <= 0; dr_i <= 0; dr_rc <= 0; dr_gap <= 1'b0;
            if (hd_op == OP_ST && !((f_dt(hd_td) == DT_FP32 || f_dt(hd_td) == DT_BF16 || f_dt(hd_td) == DT_FP8) &&
                !hd_td[100] && f_cols(hd_td) <= N && f_rows(hd_td) + {dq_acc[0][2:1], 6'd0} <= 256 &&
                !(c_x[8:7] == 2'd1 && f_cols(hd_td) != N) &&
                !(c_x[8:7] != 2'd0 && f_str(c_tc) != 16))) begin
              trap_v <= 1'b1; trap_code <= T_SHAPE;
            end else if (hd_op == OP_RS && f_str(hd_td) != 16) begin
              trap_v <= 1'b1; trap_code <= T_SHAPE;
            end else begin
              dr_busy <= 1'b1;
              e_odt <= f_dt(hd_td) == DT_FP32 ? 2'd0 : f_dt(hd_td) == DT_BF16 ? 2'd1 : 2'd2;
              if (hd_op == OP_RS) begin dr_ph <= 3'd2; dr_n <= ((f_base(hd_td) & 63) + f_rows(hd_td) * 16 + 63) / 64; end
              else if (c_x[2]) begin dr_ph <= 3'd0; dr_n <= ((f_base(c_tb) & 63) + f_cols(hd_td) * 4 + 63) / 64; end
              else if (c_x[12]) begin dr_ph <= 3'd1; dr_n <= ((f_base(c_td) & 63) + f_cols(hd_td) * 4 + 63) / 64; end
              else if (c_x[8:7] != 0) begin dr_ph <= 3'd2; dr_n <= ((f_base(c_tc) & 63) + f_rows(hd_td) * 16 + 63) / 64; end
              else dr_ph <= 3'd3;
            end
          end
          default: ;
        endcase
      end

      // ---------- LD engine
      if (ld_busy) begin
        if (m_gnt[1]) begin ld_k <= ld_k + 1; ld_sh <= ld_ra[5:0]; end
        if (ld_ph == 2'd0) begin                              // FP4 scale table
          if (m_rvalid[1]) begin
            ld_sb[ld_kr*512 +: 512] <= m_rdata[1023:512];
            ld_kr <= ld_kr + 1;
            if (ld_kr + 1 == ld_ns) begin ld_ph <= 2'd1; ld_k <= 0; ld_kr <= 0; end
          end
          if (ld_ns == 0) begin ld_ph <= 2'd1; ld_k <= 0; end
        end else if (ld_ph == 2'd1) begin                     // rows (FP8) / stored rows (FP4)
          if (m_req[1] && m_gnt[1] && (ld_ra[5:0] + ld_rb > 64)) begin
            trap_v <= 1'b1; trap_code <= T_ALIGN; ld_busy <= 1'b0;
          end
          if (m_rvalid[1]) begin
            lnw = m_rdata[1023:512] >> (ld_sh * 8);
            for (c = 0; c < 64; c = c + 1) if (c >= ld_rb) lnw[c*8 +: 8] = 8'd0;
            if (ld_tr) ld_tb[ld_kr] <= lnw;
            else begin
              w_valid <= 1'b1; w_fp4 <= 1'b0; w_krow <= ld_kr;
              for (c = 0; c < N; c = c + 1) w_row[c*16 +: 16] <= {8'd0, lnw[c*8 +: 8]};
            end
            ld_kr <= ld_kr + 1;
          end
          if ((ld_tr ? ld_C : ld_K) == ld_kr + m_rvalid[1] && ld_k >= (ld_tr ? ld_C : ld_K)) begin
            ld_ph <= 2'd2; ld_k <= ld_tr ? 8'd0 : ld_K;
          end
        end else begin                                         // feed: FP4 cell rows / FP8 zero rows
          if (ld_k < N) begin
            w_valid <= 1'b1; w_fp4 <= ld_f4; w_krow <= ld_k;
            for (c = 0; c < N; c = c + 1)
              if (ld_f4 && c < ld_C && ld_k < ld_K / 2)
                w_row[c*16 +: 16] <= {ld_sb[(ld_sa[5:0] + c * (ld_K / 32) + ld_k / 16) * 8 +: 8], ld_tb[c][ld_k*8 +: 8]};
              else if (ld_t8 && c < ld_C && ld_k < ld_K) w_row[c*16 +: 16] <= {8'd0, ld_tb[c][ld_k*8 +: 8]};
              else w_row[c*16 +: 16] <= 16'd0;
            ld_k <= ld_k + 1;
          end else begin
            ld_busy <= 1'b0; shadow_dt <= ld_f4 ? DT_FP4 : DT_FP8;
            done_v[0] <= ld_s != 0; done_s[4:0] <= ld_s;
          end
        end
      end

      // ---------- FD engine
      if (fd_busy) begin
        if (fd_ph == 1'b0) begin
          if (m_gnt[0]) fd_nr <= fd_nr + 1;
          if (m_rvalid[0]) fd_sb[fd_mr*512 +: 512] <= m_rdata[511:0];
          if (m_rvalid[0]) fd_mr <= fd_mr + 1;
          if (fd_mr + m_rvalid[0] == fd_ns) begin fd_ph <= 1'b1; fd_mr <= 0; end
        end else begin
          if (m_gnt[0]) begin
            fd_m <= fd_m + 1; sh_q <= fd_ra[5:0]; m_q <= fd_m;
            if (fd_ra[5:0] + fd_rb > 64) begin trap_v <= 1'b1; trap_code <= T_ALIGN; fd_busy <= 1'b0; end
          end
          if (m_rvalid[0]) begin
            lnw = m_rdata[511:0] >> (sh_q * 8);
            a_valid <= 1'b1; a_idx <= m_q; a_off <= {fd_acc[2:1], 6'd0}; a_acc <= fd_acc[0];
            a_z <= fd_z || zb[{fd_acc[0], 8'd0} + {fd_acc[2:1], 6'd0} + m_q]; zb[{fd_acc[0], 8'd0} + {fd_acc[2:1], 6'd0} + m_q] <= 1'b0;
            x_mode <= fd_f4;
            for (c = 0; c < N; c = c + 1) a_row[c*16 +: 16] <= {8'd0, c < fd_rb ? lnw[c*8 +: 8] : 8'd0};
            for (g = 0; g < N / 16; g = g + 1)
              a_scl[g*8 +: 8] <= (fd_f4 && g < fd_K / 32) ? fd_sb[(fd_sa[5:0] + m_q * (fd_K / 32) + g) * 8 +: 8] : 8'd0;
            fd_mr <= fd_mr + 1;
          end
          if (fd_mr + m_rvalid[0] == fd_M) begin
            fd_busy <= 1'b0;
            for (pi = PD - 1; pi >= 0; pi = pi - 1) if (!pd_v[pi]) q = pi;
            pd_v[q] <= 1'b1; pd_cnt[q] <= LAT; pd_s[q] <= fd_s; pd_sp[q] <= fd_sp;
          end
        end
      end
      // pending MX.MM completions (fixed latency, at most one finishes per cycle)
      for (pi = 0; pi < PD; pi = pi + 1)
        if (pd_v[pi]) begin
          if (pd_cnt[pi] <= 1) begin pd_v[pi] <= 1'b0; done_v[1] <= pd_s[pi] != 0; done_s[9:5] <= pd_s[pi]; end
          else pd_cnt[pi] <= pd_cnt[pi] - 1;
        end

      // ---------- ZR engine
      if (zr_busy) begin
        r_valid <= 1'b1; r_zero <= 1'b1; r_acc <= zr_a; r_row <= zr_r[7:0];
        zr_r <= zr_r + 1;
        if (zr_r == 9'd255) begin zr_busy <= 1'b0; done_v[2] <= zr_s != 0; done_s[14:10] <= zr_s; end
      end

      // ---------- DR engine
      if (dr_busy) begin
        case (dr_ph)
          3'd0, 3'd1, 3'd2: begin                               // prefetch
            if (m_gnt[2]) dr_i <= dr_i + 1;
            if (m_rvalid[2]) begin
              if (dr_ph == 3'd0) dr_bb[dr_rc*512 +: 512] <= m_rdata[1535:1024];
              else if (dr_ph == 3'd1) dr_cb[dr_rc*512 +: 512] <= m_rdata[1535:1024];
              else dr_stb[dr_rc*512 +: 512] <= m_rdata[1535:1024];
              dr_rc <= dr_rc + 1;
            end
            if (dr_i == dr_n && !m_rvalid[2] && dr_rc == dr_n) begin
              dr_i <= 0; dr_rc <= 0;
              if (dr_ph == 3'd0 && e_cs) begin dr_ph <= 3'd1; dr_n <= ((f_base(dr_tdd) & 63) + dr_C * 4 + 63) / 64; end
              else if (dr_ph <= 3'd1 && e_rowop != 0) begin dr_ph <= 3'd2; dr_n <= ((dr_sbase & 63) + dr_M * 16 + 63) / 64; end
              else begin
                dr_ph <= 3'd3;
                for (c = 0; c < N; c = c + 1) begin
                  e_brow[c*32 +: 32] <= (dr_ph == 3'd0 ? dr_bb : dr_bb) >> ((f_base(dr_tb) & 63) * 8 + c * 32);
                  e_crow[c*32 +: 32] <= dr_cb >> ((f_base(dr_tdd) & 63) * 8 + c * 32);
                end
              end
            end
          end
          3'd3: begin                                            // rows
            if (dr_rs) begin
              if (dr_r < dr_M) begin
                r_valid <= 1'b1; r_zero <= 1'b0; r_acc <= dr_acc[0]; r_row <= {dr_acc[2:1], 6'd0} + dr_r;
                r_alpha <= dr_stb >> (((dr_sbase & 63) + dr_r * 16 + 8) * 8);
                dr_r <= dr_r + 1;
              end else begin dr_busy <= 1'b0; done_v[3] <= dr_s != 0; done_s[19:15] <= dr_s; end
            end else begin
              // producer: accumulator row -> drain (2 stages), at most 4 rows in flight or queued
              dr_gap <= 1'b0;
              if (dr_r < dr_M && fq_n + dr_inf < 4 && !dr_gap) begin
                st_valid <= 1'b1; st_acc <= dr_acc[0]; st_row <= {dr_acc[2:1], 6'd0} + dr_r;
                dr_r <= dr_r + 1; dr_e0 <= dr_r; dr_gap <= e_slow;
                stz <= zb[{dr_acc[0], 8'd0} + {dr_acc[2:1], 6'd0} + dr_r];
              end
              dr_e1 <= dr_e0; dr_e2 <= dr_e1;
              // consumer: write the lines of the head row
              // (D-017: lines dr_li and dr_li + 1 on ports D and E; E alone granted rewrites its line next cycle)
              if (fq_n != 0 && m_gnt[2]) begin
                if (dr_li + 1 + dr_e2nd >= dr_wl) begin
                  dr_li <= 0; dr_w <= dr_w + 1;
                  for (q = 0; q < 3; q = q + 1) begin fq_d[q] <= fq_d[q+1]; fq_r[q] <= fq_r[q+1]; end
                end else dr_li <= dr_li + 1 + dr_e2nd;
              end
              begin : fifo_upd
                reg pop, pushr; reg [2:0] nn;
                pop = fq_n != 0 && m_gnt[2] && dr_li + 1 + dr_e2nd >= dr_wl;
                pushr = dro_v;
                nn = fq_n - pop;
                if (pushr) begin
                  for (c = 0; c < N; c = c + 1)
                    case (e_odt)
                      2'd0: fq_d[nn][c*32 +: 32] <= dro_row[c*32 +: 32];
                      2'd1: fq_d[nn][c*16 +: 16] <= dro_row[c*32 +: 16];
                      default: fq_d[nn][c*8 +: 8] <= dro_row[c*32 +: 8];
                    endcase
                  fq_r[nn] <= dro_r;
                  if (e_rowop == 2'd1)
                    dr_stb[((dr_sbase & 63) + dro_r * 16) * 8 +: 128] <= dro_stat;
                end
                fq_n <= fq_n - pop + pushr;
                dr_inf <= dr_inf + (dr_r < dr_M && fq_n + dr_inf < 4 && !dr_gap) - pushr;
              end
              if (dr_w == dr_M) begin
                if (e_rowop == 2'd1) begin dr_ph <= 3'd4; dr_i <= 0; dr_n <= ((dr_sbase & 63) + dr_M * 16 + 63) / 64; end
                else begin dr_busy <= 1'b0; done_v[3] <= dr_s != 0; done_s[19:15] <= dr_s; end
              end
            end
          end
          3'd4: begin                                            // online softmax: stat write-back
            if (m_gnt[2]) dr_i <= dr_i + 1;
            if (dr_i == dr_n) begin dr_busy <= 1'b0; done_v[3] <= dr_s != 0; done_s[19:15] <= dr_s; end
          end
          default: ;
        endcase
      end
    end
  end
  initial begin ld_sh = 0; end
endmodule
