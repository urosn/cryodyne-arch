// Xcry 0.3.7 RTL (task 20e): DMA engine of a tile: DMA.2D, DMA.GATHER, DMA.SCATTER, NOC.SEND, NOC.MCAST.
//
// Orders (in order, one at a time, as xcrysim's single DMA resource) carry their descriptors captured at issue:
// src = td[rs1], dst = td[rs2], tab = td[rs1 + 1] (GATHER) or td[rs2 + 1] (SCATTER), mcast = CSR xcry_mcast.
// An order is a list of segments (storage rows of each block, plus the block-scale table of FP4 types), each cut
// into chunks of at most 192 bytes that stay inside 3 source lines and inside one 256-byte LPDDR5X granule (the
// controller interleave), and moved by one of two paths:
//   push  (source in this tile's SRAM): read the lines (3 read ports, 2 chunks in flight), send a data flit to the
//         destination: this tile (loop back through the router), another tile, a multicast mask, or the controller
//         of the granule (xcry_nif data mesh);
//   pull  (source in another tile or in LPDDR5X): send a read request to the source; it answers with the data flit.
// Every data flit asks for an acknowledgement to this tile; the order completes when all bytes (times the number of
// multicast targets) are acknowledged, so the data is visible before the semaphore s (DMA.*: here; NOC.*: the
// destination tiles get s with the last flit). Address map as xcrysim: SRAM < 0x280000, tile t at 0x1_0000_0000 +
// t * 16 MB, LPDDR5X at 0x80_0000_0000 (controller = offset[10:8]). Prototype: same type and layout on both sides
// (no conversion), GATHER / SCATTER tables in local SRAM (<= 256 entries); trap SHAPE / RANGE otherwise.
//
// Task 85 (chip revision E, parameter REV = 1):
//   * Xcry_Zsparse: a GATHER / SCATTER table with layout bit1 holds row indices (offset = index x stride of the block
//     descriptor: source for GATHER, destination for SCATTER); on rev D such a table traps ILLEGAL.
//   * Xcry_Zkvrot: DMA.ROPE (ord_op 6) and DMA.ROPE2 (ord_op 7), positions ord_pos = td[rs1+1], cos / sin
//     ord_cs = td[rs1+2], raw destination of DMA.ROPE2 ord_tab = td[rs2+1]. Done in passes: (0) read the U32
//     positions and check them against cs.rows (RANGE before anything is written), (A) DMA.2D source -> destination
//     (DMA.ROPE) or source -> raw (DMA.ROPE2), (A2, DMA.ROPE2 with dst.cols > R) raw columns [R, dst.cols) ->
//     destination, (B) xcry_rope rotates the first R columns of every row from the destination in place (DMA.ROPE)
//     or from the raw rows (DMA.ROPE2) into the destination. Cycle check against equation (2) (results/rope_cycles.md):
//     DMA.ROPE with a local source of the destination's shape (same place or no overlap) skips pass A and rotates
//     from the source; DMA.ROPE2 with its source outside this tile runs passes A and B in groups of RG = 16 rows, pass
//     A up to RK = 2 groups ahead of the engine, which takes every group whose raw rows are all written (counted
//     from the sink_w writes the network interface reports, not from the acknowledgements; ord_pos is indexed from
//     the first row handed; the raw rows must not overlap the destination rows of a later group). A pass A
//     write and an engine write leaving in the same cycle both count toward `total`. Prototype limits (trap SHAPE): element type FP32, BF16 or
//     FP8 E4M3, the same on every side; destination, raw rows, positions and cos / sin in local SRAM; at most 256
//     rows; R <= 128. Parameters LANES (pairs per cycle) and WB (bytes
//     per output chunk) of xcry_rope; defaults 16 / 64 decided in D-019.
module xcry_dma #(parameter NT = 24, parameter ME = 0, parameter QD = 8, parameter REV = 0,
                  parameter LANES = 16, parameter WB = 64) (
  input clk, input rst,
  input ord_valid, output ord_ready, input [2:0] ord_op, input [127:0] ord_src, input [127:0] ord_dst,
  input [127:0] ord_tab, input [NT-1:0] ord_mc, input [3:0] ord_w, input [4:0] ord_s,
  input [127:0] ord_pos, input [127:0] ord_cs,
  output sw_want, output [3:0] sw_sem, input sw_grant,
  output reg done_v, output reg [4:0] done_s, output reg trap_v, output reg [7:0] trap_code,
  output reg [1596+NT:0] d_out, output reg d_out_v, input d_out_r,
  output reg [124+NT:0] q_out, output reg q_out_v, input q_out_r,
  input [8:0] ack_bytes, input [53:0] sink_w,
  output reg [2:0] m_req, output reg [95:0] m_addr, input [2:0] m_gnt, input [2:0] m_rvalid, input [1535:0] m_rdata,
  output busy, output reg [63:0] bytes_moved
);
  localparam OP_2D = 3'd0, OP_GA = 3'd1, OP_SC = 3'd2, OP_SEND = 3'd4, OP_MC = 3'd5, OP_RP = 3'd6, OP_RP2 = 3'd7;
  localparam [39:0] SRAM_SIZE = 40'h280000, RBASE = 40'h01_0000_0000, RSTR = 40'h0100_0000, DBASE = 40'h80_0000_0000;
  localparam WD = 1596, WR = 124, FD = WD + NT + 1, FR = WR + NT + 1;

  function [39:0] f_base(input [127:0] d);  f_base = d[39:0];    endfunction
  function [15:0] f_rows(input [127:0] d);  f_rows = d[55:40];   endfunction
  function [15:0] f_cols(input [127:0] d);  f_cols = d[71:56];   endfunction
  function [23:0] f_str(input [127:0] d);   f_str = d[95:72];    endfunction
  function [3:0]  f_dt(input [127:0] d);    f_dt = d[99:96];     endfunction
  function [39:0] f_soff(input [127:0] d);  f_soff = {{16{d[127]}}, d[127:104]}; endfunction
  function [2:0] ebits(input [3:0] dt);     // log2 of 2 x element bytes (FP4 = 0.5 byte -> 0)
    case (dt) 4'd0, 4'd8: ebits = 3; 4'd1, 4'd2: ebits = 2; 4'd5, 4'd6: ebits = 0; default: ebits = 1; endcase
  endfunction
  function [4:0] mc_tile(input [2:0] k);   // router of LPDDR5X controller k (north row 0, south row 3)
    reg [2:0] c; begin c = (k[1:0] == 0) ? 0 : (k[1:0] == 1) ? 2 : (k[1:0] == 2) ? 3 : 5; mc_tile = k[2] ? 18 + c : c; end
  endfunction
  // where an address lives: 0 local, 1 other tile, 2 LPDDR5X, 3 not supported
  function [1:0] cls(input [39:0] a);
    if (a < SRAM_SIZE) cls = 0;
    else if (a >= RBASE && a < RBASE + NT * RSTR) cls = ((a - RBASE) >> 24) == ME ? 0 : 1;
    else if (a >= DBASE) cls = 2;
    else cls = 3;
  endfunction
  function [39:0] loc(input [39:0] a);     // offset inside its place
    if (a < SRAM_SIZE) loc = a;
    else if (a < DBASE) loc = a & 40'hFF_FFFF;
    else loc = a - DBASE;
  endfunction

  // ================= queue
  reg [2:0] q_op [0:QD-1]; reg [127:0] q_src [0:QD-1], q_dst [0:QD-1], q_tab [0:QD-1];
  reg [NT-1:0] q_mc [0:QD-1]; reg [3:0] q_w [0:QD-1]; reg [4:0] q_s [0:QD-1]; reg [4:0] qn;
  reg [127:0] q_pos [0:QD-1], q_cs [0:QD-1];
  assign ord_ready = qn < QD;
  reg run; assign busy = run || qn != 0;
  assign sw_want = qn != 0 && !run; assign sw_sem = q_w[0];
  wire start = sw_want && sw_grant;

  // ================= current order
  reg [2:0] op; reg [127:0] S, D, TB; reg [NT-1:0] mcm; reg [4:0] os;
  reg [1:0] ph;                              // 0 table, 1 rows, 2 scales, 3 wait for acks
  reg [8:0] nblk, k; reg [15:0] r; reg [15:0] off; reg [31:0] tab [0:255];
  reg [8:0] tl;                              // table lines read
  // task 85: DMA.ROPE / ROPE2 state: kind (0 none, 1 ROPE, 2 ROPE2), pass (0 A, 1 A2, 2 B), descriptors
  reg [1:0] rk, rph; reg rbad, rgo, rskip; reg [127:0] RX, RY, RW, RC; reg [15:0] rrows;
  // task 85, DMA.ROPE2 from LPDDR5X or another tile: pass A in groups of RG rows, the engine rotating the groups that
  // have arrived while the next ones arrive (rov); RS full source, EY engine destination, rofs first row handed to
  // the engine, rall all rows
  localparam RG = 16;
  reg rov, rbdone; reg [127:0] RS, EY; reg [15:0] rg, rofs, rall;
  // Several groups in flight: pass A runs up to RK groups ahead of the engine (fg: group whose pass A is issued;
  // RK = 2 measured best: 4 lets some tiles crowd the shared controllers and slows the slowest tile of the chip).
  // The network interface reports every data flit it writes into this SRAM with an acknowledgement to this tile
  // (sink_w); the writes into the raw rows of groups rg .. rg + RK - 1 are counted per group (gcnt, gb = first raw
  // byte of group rg), and group rg goes to the engine as soon as all its raw bytes are written. The acknowledgement
  // count alone cannot tell this: the controllers answer out of order across groups and the rotated rows are
  // acknowledged on the same mesh.
  localparam RK = 2;
  reg [15:0] fg; reg [39:0] gb; reg [23:0] gcnt [0:RK-1];
  wire sw_v = sink_w[53] && sink_w[52:48] == ME[4:0];
  wire [39:0] sw_a = sink_w[47:8]; wire [7:0] sw_n = sink_w[7:0];
  wire [39:0] gstep = {16'd0, f_str(RW)} << 4;                 // raw bytes between groups (RG = 16 rows)
  wire [39:0] goff = sw_a - gb;
  reg [2:0] gslot; integer gj;                                  // group of the write: rg + gslot, 7 none
  always @* begin
    gslot = 3'd7;
    if (sw_a >= gb) for (gj = RK - 1; gj >= 0; gj = gj - 1) if (goff < gstep * (gj + 1)) gslot = gj[2:0];
  end
  wire [23:0] growb = ({8'd0, f_cols(RS)} << ebits(f_dt(RS))) >> 1;
  function [127:0] f_grp(input [127:0] d, input [15:0] r0, input [15:0] n);   // rows [r0, r0 + n) of d
    f_grp = {d[127:56], n, f_base(d) + r0 * f_str(d)};
  endfunction
  function [15:0] f_gn(input [15:0] all, input [15:0] r0);                      // rows of the group from r0
    f_gn = (all - r0 > RG) ? RG : all - r0;
  endfunction
  wire [8:0] tlines = ({5'd0, TB[5:0]} + nblk * 4 + 63) >> 6;   // 20i: the table may start inside a line
  reg [47:0] total, acked;
  // block shape: src (2D, GATHER, SEND, MCAST) or dst (SCATTER)
  wire [127:0] B = (op == OP_SC) ? D : S;
  wire bT = B[100];
  wire [15:0] bR = f_rows(B), bC = f_cols(B);
  wire [15:0] outer = bT ? bC : bR, inner = bT ? bR : bC;
  wire [2:0] eb2 = ebits(f_dt(B));
  wire [23:0] rowb = (inner << eb2) >> 1;
  wire [23:0] sclb = (f_dt(B) == 4'd5) ? (bR * bC) >> 5 : (f_dt(B) == 4'd6) ? (bR * bC) >> 4 : 24'd0;
  wire fp4 = f_dt(B) == 4'd5 || f_dt(B) == 4'd6;
  // segment (row r of block k, or its scale table)
  // task 85: layout bit1 of the table = row indices (offset = index x stride of the block descriptor)
  wire [39:0] toff_s = TB[101] ? tab[k] * f_str(S) : {8'd0, tab[k]};
  wire [39:0] toff_d = TB[101] ? tab[k] * f_str(D) : {8'd0, tab[k]};
  wire [39:0] sbase = (op == OP_GA) ? f_base(S) + toff_s : f_base(S);
  wire [39:0] dbase = (op == OP_SC) ? f_base(D) + toff_d : f_base(D);
  wire [31:0] sr = (op == OP_SC) ? k * outer + r : r, dr = (op == OP_GA) ? k * outer + r : r;
  wire [39:0] sa = (ph == 2'd2) ? sbase + f_soff(S) + ((op == OP_SC) ? k * sclb : 0) : sbase + sr * f_str(S);
  wire [39:0] da = (ph == 2'd2) ? dbase + f_soff(D) + ((op == OP_GA) ? k * sclb : 0) : dbase + dr * f_str(D);
  // rows that follow each other on both sides (stride == row bytes) move as one segment
  wire mrg = f_str(S) == rowb && f_str(D) == rowb;
  wire [15:0] nrow = mrg ? 16'd1 : outer;
  wire [23:0] slen = (ph == 2'd2) ? sclb : mrg ? rowb * outer : rowb;
  wire [39:0] cs = sa + off, cd = da + off;
  wire [1:0] scl = cls(cs), dcl = cls(op == OP_MC ? RBASE : cd);
  wire [39:0] sl = loc(cs), dl = (op == OP_MC) ? cd : loc(cd);
  wire [23:0] rem = slen - off;
  reg [7:0] cn;                              // chunk length
  always @* begin
    cn = (rem > 192) ? 8'd192 : rem[7:0];
    if (cn > 192 - sl[5:0]) cn = 192 - sl[5:0];
    if (scl == 2 && cn > 256 - sl[7:0]) cn = 256 - sl[7:0];
    if (dcl == 2 && cn > 256 - dl[7:0]) cn = 256 - dl[7:0];
  end
  // destination of the chunk's data and its acknowledgement count
  wire [NT-1:0] me_m = {{(NT-1){1'b0}}, 1'b1} << ME;
  wire [4:0] dtile = (cd - RBASE) >> 24;
  wire [NT-1:0] dmask = (op == OP_MC) ? mcm : (dcl == 0) ? me_m : (dcl == 1) ? ({{(NT-1){1'b0}}, 1'b1} << dtile) :
                        ({{(NT-1){1'b0}}, 1'b1} << mc_tile(dl[10:8]));
  wire dedge = op != OP_MC && dcl == 2;
  wire [4:0] stile = (cs - RBASE) >> 24;
  wire [NT-1:0] smask = (scl == 1) ? ({{(NT-1){1'b0}}, 1'b1} << stile) : ({{(NT-1){1'b0}}, 1'b1} << mc_tile(sl[10:8]));
  // last chunk of the order (NOC.*: carries the destination semaphore)
  wire last_chunk = (off + cn >= slen) && ((ph == 2'd1 && !fp4 && r + 1 >= nrow) || ph == 2'd2) && k + 1 >= nblk;
  wire [4:0] fs = (op == OP_SEND || op == OP_MC) ? os : 5'd0;

  // ================= push slots (2 chunks in flight, completed in order)
  reg pv [0:1]; reg [2:0] pneed [0:1], pg [0:1], pd [0:1]; reg [511:0] pl [0:1][0:2];
  reg [39:0] pa [0:1]; reg [7:0] pn [0:1]; reg [NT-1:0] pm [0:1]; reg pe [0:1]; reg [39:0] pda [0:1];
  reg plast [0:1]; reg ph_ [0:1]; reg pt;   // pt: oldest slot
  wire free0 = !pv[0], free1 = !pv[1];
  integer i, j;
  // read port requests: oldest slot first
  integer ci, cj, ck;
  always @* begin
    m_req = 3'b0; m_addr = 96'd0;
    if (run && ph == 2'd0 && tl < tlines) begin m_req[0] = 1'b1; m_addr[31:0] = (f_base(TB) >> 6) + tl; end
    for (ci = 0; ci < 3; ci = ci + 1)
      for (cj = 0; cj < 2; cj = cj + 1)
        if (!m_req[ci] && pv[pt ^ cj] && pneed[pt ^ cj][ci] && !pg[pt ^ cj][ci]) begin
          m_req[ci] = 1'b1; m_addr[ci*32 +: 32] = (pa[pt ^ cj][31:0] >> 6) + ci;
        end
    if (r_busy) begin m_req = r_req; m_addr = r_addr; end            // task 85: pass B reads
  end
  reg [2:0] gsl [0:2];                       // which slot each port serves this cycle
  always @* for (ck = 0; ck < 3; ck = ck + 1)
    gsl[ck] = (pv[pt] && pneed[pt][ck] && !pg[pt][ck]) ? {2'b0, pt} : {2'b0, ~pt};
  reg [2:0] rsl [0:2];                       // slot of the data returning on each port
  wire can_chunk = run && (ph == 2'd1 || ph == 2'd2) && off < slen;
  wire push = scl == 0;
  // a new chunk may be taken when a slot is free (push) or the request output is free (pull)
  wire take = can_chunk && (push ? (free0 || free1) : (!q_out_v || q_out_r));

  reg [1535:0] cat, rd8;
  reg two, ill, shp, skp; reg [127:0] xs, xd, xr, xp, xc;           // task 85: DMA.ROPE checks at start
  reg [39:0] xse, xde;                                               // end of the source / destination bytes
  // ================= task 85: rotation engine (pass B of DMA.ROPE / DMA.ROPE2)
  wire [2:0] r_req; wire [95:0] r_addr; wire r_ov, r_busy; wire [7:0] r_len, r_row; wire [39:0] r_oa;
  wire [WB*8-1:0] r_data;
  wire [31:0] r_pos = tab[rofs + r_row];
  wire pslot_out = pv[pt] && (pd[pt] == pneed[pt]) && (!d_out_v || d_out_r);
  wire r_or = r_ov && !pslot_out && (!d_out_v || d_out_r);
  generate if (REV != 0) begin : g_rope          // rev D has no rotation engine (DMA.ROPE / ROPE2 trap ILLEGAL in the core)
    xcry_rope #(.LANES(LANES), .WB(WB)) rope (.clk(clk), .rst(rst), .go(rgo), .X(RX), .Y(EY), .CS(RC), .nrows(rrows),
      .row(r_row), .pos(r_pos), .m_req(r_req), .m_addr(r_addr), .m_gnt(m_gnt), .m_rvalid(m_rvalid), .m_rdata(m_rdata),
      .o_v(r_ov), .o_len(r_len), .o_addr(r_oa), .o_data(r_data), .o_r(r_or), .busy(r_busy));
  end else begin : g_norope
    assign r_req = 3'd0; assign r_addr = 96'd0; assign r_ov = 1'b0; assign r_busy = 1'b0; assign r_len = 8'd0;
    assign r_row = 8'd0; assign r_oa = 40'd0; assign r_data = {WB*8{1'b0}};
  end endgenerate
  // task 85: the engine is free and group rg of DMA.ROPE2 is complete in SRAM: it takes every complete group from rg
  // on in one go (gnh groups, ghr rows), so it pays its start and its drain once for them
  reg [2:0] gnh; reg [15:0] ghr; integer gi;
  always @* begin
    gnh = 3'd0;
    for (gi = 0; gi < RK; gi = gi + 1)
      if (gnh == gi && (rg + gi) * RG < rall && gcnt[gi] >= {8'd0, f_gn(rall, (rg + gi) * RG)} * growb) gnh = gi + 1;
    ghr = (rall - rg * RG > gnh * RG) ? gnh * RG : rall - rg * RG;
  end
  wire ghand = run && rov && !r_busy && !rgo && gnh != 0;
  always @(posedge clk) begin
    done_v <= 1'b0; trap_v <= 1'b0;
    if (rst) begin
      qn <= 0; run <= 0; acked <= 0; total <= 0; rgo <= 0; rk <= 0; rph <= 0; rskip <= 0; rov <= 0; rbdone <= 0; rofs <= 0; pv[0] <= 0; pv[1] <= 0; pt <= 0; d_out_v <= 0; q_out_v <= 0; bytes_moved <= 0;
    end else begin
      // ---------- queue
      if (start) for (i = 0; i < QD - 1; i = i + 1) begin
        q_op[i] <= q_op[i+1]; q_src[i] <= q_src[i+1]; q_dst[i] <= q_dst[i+1]; q_tab[i] <= q_tab[i+1];
        q_mc[i] <= q_mc[i+1]; q_w[i] <= q_w[i+1]; q_s[i] <= q_s[i+1]; q_pos[i] <= q_pos[i+1]; q_cs[i] <= q_cs[i+1];
      end
      if (ord_valid && ord_ready) begin
        i = qn - start;
        q_op[i] <= ord_op; q_src[i] <= ord_src; q_dst[i] <= ord_dst; q_tab[i] <= ord_tab; q_mc[i] <= ord_mc;
        q_w[i] <= ord_w; q_s[i] <= ord_s; q_pos[i] <= ord_pos; q_cs[i] <= ord_cs;
      end
      qn <= qn + (ord_valid && ord_ready) - start;
      // ---------- start an order
      if (start) begin
        op <= q_op[0]; S <= q_src[0]; D <= q_dst[0]; TB <= q_tab[0]; mcm <= q_mc[0]; os <= q_s[0];
        k <= 0; r <= 0; off <= 0; tl <= 0; acked <= 0; total <= 0;
        nblk <= (q_op[0] == OP_GA || q_op[0] == OP_SC) ? f_rows(q_tab[0]) * f_cols(q_tab[0]) : 9'd1;
        rk <= 2'd0; rph <= 2'd0; rbad <= 1'b0; rov <= 1'b0; rbdone <= 1'b0; rofs <= 0;
        if (q_op[0] == OP_RP || q_op[0] == OP_RP2) begin                 // task 85: DMA.ROPE / DMA.ROPE2
          two = q_op[0] == OP_RP2;
          xs = q_src[0]; xd = q_dst[0]; xr = q_tab[0]; xp = q_pos[0]; xc = q_cs[0];
          ill = (two ? ((xs[100] | xd[100] | xr[100]) || f_rows(xd) != f_rows(xs) || f_cols(xd) > f_cols(xs) ||
                        f_rows(xr) != f_rows(xs) || f_cols(xr) != f_cols(xs))
                     : ((xs[100] | xd[100]) || f_rows(xs) != f_rows(xd) || f_cols(xs) != f_cols(xd))) ||
                f_dt(xp) != 4'd8 || (f_dt(xc) != 4'd0 && f_dt(xc) != 4'd1);
          shp = f_cols(xc) % 2 != 0 || f_cols(xc) > f_cols(xd) || f_rows(xp) * f_cols(xp) != f_rows(xs) ||
                // prototype limits
                f_dt(xs) != f_dt(xd) || (two && f_dt(xr) != f_dt(xs)) ||
                (f_dt(xs) != 4'd0 && f_dt(xs) != 4'd1 && f_dt(xs) != 4'd3) || f_cols(xc) > 128 || f_rows(xs) > 256 ||
                f_base(xd) >= SRAM_SIZE || (two && f_base(xr) >= SRAM_SIZE) || f_base(xp) >= SRAM_SIZE ||
                f_base(xc) >= SRAM_SIZE;
          // DMA.ROPE with the source in this tile's SRAM, every column rotated (R = cols) and the source either the
          // destination itself or apart from it: the engine reads the source directly, no pass A
          xse = f_base(xs) + (f_rows(xs) - 1) * f_str(xs) + ((f_cols(xs) << ebits(f_dt(xs))) >> 1);
          xde = f_base(xd) + (f_rows(xd) - 1) * f_str(xd) + ((f_cols(xd) << ebits(f_dt(xd))) >> 1);
          skp = !two && f_base(xs) < SRAM_SIZE && f_cols(xc) == f_cols(xd) && f_cols(xs) == f_cols(xd) &&
                f_rows(xs) == f_rows(xd) && f_dt(xs) == f_dt(xd) &&
                ((f_base(xs) == f_base(xd) && f_str(xs) == f_str(xd)) || xse <= f_base(xd) || xde <= f_base(xs));
          op <= OP_2D; D <= two ? xr : xd; TB <= xp; nblk <= f_rows(xp) * f_cols(xp);
          rk <= two ? 2'd2 : 2'd1; RX <= two ? xr : (skp ? xs : xd); RY <= xd; RW <= xr; RC <= xc; rrows <= f_rows(xs);
          rskip <= skp; EY <= xd; rofs <= 0; rall <= f_rows(xs); RS <= xs; rg <= 0; rbdone <= 1'b0;
          fg <= 0; gb <= f_base(xr);
          rov <= two && cls(f_base(xs)) != 0;
          if (two && cls(f_base(xs)) != 0) begin
            S <= f_grp(xs, 0, f_gn(f_rows(xs), 0)); D <= f_grp(xr, 0, f_gn(f_rows(xs), 0));
          end
          if (ill) begin trap_v <= 1'b1; trap_code <= 8'h01; end
          else if (shp) begin trap_v <= 1'b1; trap_code <= 8'h05; end
          else begin run <= 1'b1; ph <= 2'd0; end
        end else if ((q_op[0] == OP_GA || q_op[0] == OP_SC) && q_tab[0][101] && REV == 0) begin
          trap_v <= 1'b1; trap_code <= 8'h01;                            // row indices need Xcry_Zsparse
        end else if (f_dt(q_src[0]) != f_dt(q_dst[0]) || q_src[0][100] != q_dst[0][100] ||
            (q_op[0] != OP_GA && q_op[0] != OP_SC && (f_rows(q_src[0]) != f_rows(q_dst[0]) || f_cols(q_src[0]) != f_cols(q_dst[0]))) ||
            ((q_op[0] == OP_GA || q_op[0] == OP_SC) && (f_rows(q_tab[0]) * f_cols(q_tab[0]) > 256 || f_base(q_tab[0]) >= SRAM_SIZE))) begin
          trap_v <= 1'b1; trap_code <= 8'h05;
        end else begin
          run <= 1'b1; ph <= (q_op[0] == OP_GA || q_op[0] == OP_SC) ? 2'd0 : 2'd1;
        end
      end
      // ---------- table (U32 offsets, 16 per line)
      if (run && ph == 2'd0) begin
        if (m_gnt[0]) tl <= tl + 1;
        if (m_rvalid[0]) for (i = 0; i < 16; i = i + 1)
          if ((tl - 1) * 16 + i >= TB[5:2] && (tl - 1) * 16 + i - TB[5:2] < 256) begin
            tab[(tl - 1) * 16 + i - TB[5:2]] <= m_rdata[i*32 +: 32];
            if (rk != 0 && (tl - 1) * 16 + i - TB[5:2] < nblk && m_rdata[i*32 +: 32] >= f_rows(RC)) rbad <= 1'b1;
          end
        if (tl >= tlines && !m_rvalid[0] && !m_gnt[0]) begin
          ph <= (rk != 0 && rskip) ? 2'd3 : 2'd1;                        // task 85: no pass A
          if (rk != 0) begin                                             // task 85: positions read
            nblk <= 9'd1;
            if (rbad) begin trap_v <= 1'b1; trap_code <= 8'h02; run <= 1'b0; end   // RANGE: nothing written
          end
        end
      end
      // ---------- chunks
      if (take) begin
        if (scl == 3 || dcl == 3 || (push == 0 && (op == OP_MC))) begin trap_v <= 1'b1; trap_code <= 8'h02; run <= 1'b0; end
        else if (push) begin
          j = free0 ? ((!free1 || pt == 1'b0) ? 0 : 0) : 1;
          if (free0 && free1) j = pt;
          if (!free0 && free1) j = 1;
          if (free0 && !free1) j = 0;
          pv[j] <= 1'b1; pa[j] <= sl; pn[j] <= cn; pm[j] <= dmask; pe[j] <= dedge; pda[j] <= dl;
          pneed[j] <= (3'd1 << ((sl[5:0] + cn + 63) >> 6)) - 1; pg[j] <= 0; pd[j] <= 0; plast[j] <= last_chunk;
        end else begin
          q_out_v <= 1'b1;
          q_out <= {scl == 2, smask, ME[4:0], last_chunk ? 1'b1 : 1'b0, last_chunk ? fs : 5'd0, dl, dedge, dmask, cn, sl};
        end
        // (task 85: a rotated chunk of the engine may leave in the same cycle, see r_or below)
        total <= total + cn * ((op == OP_MC) ? $countones(mcm) : 1) + ((r_or && !pslot_out) ? r_len : 0);
        bytes_moved <= bytes_moved + cn + ((r_or && !pslot_out) ? r_len : 0);
        // advance
        if (off + cn < slen) off <= off + cn;
        else begin
          off <= 0;
          if (ph == 2'd1 && r + 1 < nrow) r <= r + 1;
          else if (ph == 2'd1 && fp4) ph <= 2'd2;
          else begin
            r <= 0; ph <= 2'd1;
            if (k + 1 < nblk) k <= k + 1;
            else if (rov && (fg + 1) * RG < rall && fg + 1 < rg + RK) begin       // task 85: next group of pass A
              fg <= fg + 1;
              S <= f_grp(RS, (fg + 1) * RG, f_gn(rall, (fg + 1) * RG)); D <= f_grp(RW, (fg + 1) * RG, f_gn(rall, (fg + 1) * RG));
            end else ph <= 2'd3;
          end
        end
      end else if (q_out_v && q_out_r) q_out_v <= 1'b0;
      // ---------- push slots: grants, data, completion in order
      for (i = 0; i < 3; i = i + 1) begin
        if (m_gnt[i] && !(run && ph == 2'd0 && i == 0) && !r_busy) begin pg[gsl[i]][i] <= 1'b1; rsl[i] <= gsl[i]; end
        if (m_rvalid[i] && !(run && ph == 2'd0 && i == 0) && !r_busy) begin pl[rsl[i]][i] <= m_rdata[i*512 +: 512]; pd[rsl[i]][i] <= 1'b1; end
      end
      if (pv[pt] && (pd[pt] == pneed[pt]) && (!d_out_v || d_out_r)) begin
        cat = {pl[pt][2], pl[pt][1], pl[pt][0]};
        rd8 = cat >> (pa[pt][5:0] * 8);
        for (i = 0; i < 192; i = i + 1) if (i >= pn[pt]) rd8[i*8 +: 8] = 8'd0;
        d_out <= {pe[pt], pm[pt], 1'b1, ME[4:0], plast[pt], plast[pt] ? fs : 5'd0, pn[pt], pda[pt], rd8};
        d_out_v <= 1'b1; pv[pt] <= 1'b0; pt <= ~pt;
      end else if (r_or) begin                                           // task 85: a rotated chunk to this tile
        d_out <= {1'b0, me_m, 1'b1, ME[4:0], 1'b0, 5'd0, r_len, r_oa, {(1536 - WB * 8){1'b0}}, r_data};
        d_out_v <= 1'b1;
        if (!take) begin total <= total + r_len; bytes_moved <= bytes_moved + r_len; end
      end else if (d_out_r) d_out_v <= 1'b0;
`ifdef DBG
      if (take) $display("%0t DMA%0d take ph%0d k%0d r%0d off%0d cn%0d push%0d scl%0d dcl%0d sl=%h dl=%h mask=%h last%0d", $time, ME, ph, k, r, off, cn, push, scl, dcl, sl, dl, dmask, last_chunk);
      if (d_out_v && d_out_r) $display("%0t DMA%0d flit out", $time, ME);
      if (q_out_v && q_out_r) $display("%0t DMA%0d req out", $time, ME);
      if (ack_bytes != 0) $display("%0t DMA%0d ack %0d (acked %0d total %0d)", $time, ME, ack_bytes, acked, total);
      if (start) $display("%0t DMA%0d start op%0d", $time, ME, q_op[0]);
`endif
      // ---------- acknowledgements and completion
      if (!start) acked <= acked + ack_bytes;   // acks of an order never arrive before it starts
      rgo <= 1'b0;
      // task 85, DMA.ROPE2 groups (rov): raw bytes written per group; group rg to the engine when complete and free
      for (i = 0; i < RK; i = i + 1)
        gcnt[i] <= start ? 24'd0 : (ghand ? ((i + gnh < RK) ? gcnt[(i + gnh) % RK] : 24'd0) : gcnt[i]) +
                   ((sw_v && rov && {1'b0, gslot} == i + (ghand ? gnh : 0)) ? {16'd0, sw_n} : 24'd0);
      if (ghand) begin
        RX <= f_grp(RW, rg * RG, ghr); EY <= f_grp(RY, rg * RG, ghr);
        rrows <= ghr; rofs <= rg * RG; rgo <= f_cols(RC) != 0; rg <= rg + gnh; gb <= gb + gstep * gnh;
        if ((rg + gnh) * RG >= rall) begin rov <= 1'b0; rbdone <= 1'b1; end   // last group: then A2 if needed, done
      end
      // pass A of the next group when the window has room again
      if (run && rov && ph == 2'd3 && (fg + 1) * RG < rall && fg + 1 < rg + (ghand ? gnh : 0) + RK) begin
        ph <= 2'd1; k <= 0; r <= 0; off <= 0; fg <= fg + 1;
        S <= f_grp(RS, (fg + 1) * RG, f_gn(rall, (fg + 1) * RG)); D <= f_grp(RW, (fg + 1) * RG, f_gn(rall, (fg + 1) * RG));
      end
      if (run && ph == 2'd3 && !pv[0] && !pv[1] && !d_out_v && !q_out_v && acked + ack_bytes >= total && !r_busy && !rgo) begin
        if (rov) begin
          // task 85: groups are still to rotate (handed to the engine below, pass A reopened by the window)
        end else if (rk != 0 && rph == 2'd0 && rk == 2'd2 && f_cols(RY) > f_cols(RC)) begin
          // task 85, pass A2: raw columns [R, dst.cols) -> destination
          rph <= 2'd1; ph <= 2'd1; k <= 0; r <= 0; off <= 0;
          S <= {RW[127:72], f_cols(RY) - f_cols(RC), RW[55:40], f_base(RW) + ((f_cols(RC) << ebits(f_dt(RW))) >> 1)};
          D <= {RY[127:72], f_cols(RY) - f_cols(RC), RY[55:40], f_base(RY) + ((f_cols(RC) << ebits(f_dt(RY))) >> 1)};
        end else if (rk != 0 && rph != 2'd2 && f_cols(RC) != 0 && !rbdone) begin
          rph <= 2'd2; rgo <= 1'b1;                                      // pass B: rotate
        end else begin
          run <= 1'b0;
          done_v <= (op == OP_SEND || op == OP_MC) ? 1'b0 : (os != 0); done_s <= os;
        end
      end
    end
  end
endmodule
