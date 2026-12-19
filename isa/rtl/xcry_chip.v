// Xcry 0.3.7 RTL (task 20j): chip top. COLS x ROWS tiles on three meshes (data, request, acknowledgement),
// 8 LPDDR5X controller ports on the north / south mesh edges (columns 0, 2, 3, 5), and the host bus of the chip
// controller.
//
// Bought IP is outside this file: the LPDDR5X controllers + PHY attach to the edge ports (mc_*; MC_STUB = 1 puts
// the behavioural xcry_mc_stub there for simulation), and the PCIe controller (V80: QDMA) and the CVA6 chip
// controller both drive the host bus (h_*). The host bus here is the controller's view of the tiles:
//   h_sel = 0: instruction memory word  (h_tile, h_addr = word index, h_wdata[31:0])
//   h_sel = 1: SRAM line                (h_tile, h_addr = line, h_wdata / h_rdata 512 bits; read data next cycle)
//   h_sel = 2: run bits                 (h_wdata[NT-1:0]: 1 = core runs, 0 = core and units held in reset)
// Status: halted / busy / trap per tile. FULL selects the tiles that carry MX0, VPU and STU (the others have
// core, DMA and SRAM only, and with REV = 1 they stay rev D: no rotation engine) so that simulation and the 4-tile
// FPGA build (20l) stay small.
//
// P-018 (DFT): JTAG TAP (tck, tms, tdi, tdo, trst_n; xcry_dft.v) with MBIST start / status of every tile and a
// tile disable mask; fuse_dis = disable mask from the fuse macro (bought IP; harvested tiles of a binned part).
// A disabled tile is held in reset whatever the run bits say, and its mesh ports sink every flit sent to it and
// send nothing, so the routers (outside the tile) keep the mesh working around it. test_mode = 1 (scan test)
// holds every tile in reset; scan_en is reserved for the DFT tool, which inserts the scan chains, the on-chip clock
// controllers and the boundary register (P-018, what the RTL must and must not do).
module xcry_chip #(parameter COLS = 6, parameter ROWS = 4, parameter [63:0] FULL = 64'hFFFFFF, parameter NMX = 1,
                   parameter [63:0] PRESENT = 64'hFFFFFF, parameter MC_STUB = 1, parameter MC_LAT = 0,
                   parameter MCSIZE = 65536, parameter DEPTH = 1280, parameter [63:0] MXM = 64'hFFFFFF, parameter REV = 0,
                   parameter MC_ASYNC = 0) (
  input clk, input rst,
  input h_valid, input h_we, input [1:0] h_sel, input [4:0] h_tile, input [31:0] h_addr, input [511:0] h_wdata,
  output h_ready, output h_rvalid, output reg [511:0] h_rdata,
  output [COLS*ROWS-1:0] halted, output [COLS*ROWS-1:0] busy, output [COLS*ROWS-1:0] trap, output [63:0] cycles,
  input mc_dump,
  // LPDDR5X controller ports k = 0..7 when MC_STUB = 0 (data flits in / out, read requests, acknowledgements)
  output [8*(1597+COLS*ROWS)-1:0] mc_d_in, output [7:0] mc_d_in_v, input [7:0] mc_d_in_r,
  input [8*(1597+COLS*ROWS)-1:0] mc_d_out, input [7:0] mc_d_out_v, output [7:0] mc_d_out_r,
  output [8*(125+COLS*ROWS)-1:0] mc_q_in, output [7:0] mc_q_in_v, input [7:0] mc_q_in_r,
  input [8*(9+COLS*ROWS)-1:0] mc_k_out, input [7:0] mc_k_out_v, output [7:0] mc_k_out_r,
  // P-018: test access and harvesting
  input tck, input tms, input tdi, input trst_n, output tdo, output tdo_en,
  input test_mode, input scan_en, input [COLS*ROWS-1:0] fuse_dis,
  // P-019: clock of the LPDDR5X controller side. MC_ASYNC = 1: every controller port crosses through xcry_afifo and
  // the mc_* ports (or the stub) live in mc_clk; MC_ASYNC = 0: one clock, mc_clk unused
  input mc_clk
);
// MXM: of the FULL tiles, those that carry MX0 (the 4-tile V80 build fits two 64 x 64 arrays, see fpga/README.md).
// PRESENT: tiles that exist (the 4-tile FPGA build keeps the 6 x 4 mesh and leaves 20 tile slots empty).
  localparam NT = COLS * ROWS, WD = 1596, WR = 124, WA = 8, FD = WD + NT + 1, FR = WR + NT + 1, FA = WA + NT + 1;
  reg [63:0] cyc; always @(posedge clk) cyc <= rst ? 64'd0 : cyc + 1; assign cycles = cyc;
  reg [NT-1:0] run;
  always @(posedge clk) if (rst) run <= 0; else if (h_valid && h_we && h_sel == 2) run <= h_wdata[NT-1:0];
  // ---------------- P-018: DFT. TAP in the tck domain; every crossing through xcry_sync2 (quasi-static, rule R4)
  wire j_go; wire [4:0] j_sel; wire [NT-1:0] j_dis;
  wire [NT-1:0] mb_busy, mb_done, mb_fail; wire [NT*36-1:0] mb_res;
  wire [NT-1:0] mb_done_t, mb_fail_t; wire [35:0] mb_addr_t;
  wire go_s; wire [4:0] sel_s; wire [NT-1:0] jdis_s;
  xcry_dft_tap #(.NT(NT)) tap (.tck(tck), .tms(tms), .tdi(tdi), .trst_n(trst_n), .tdo(tdo), .tdo_en(tdo_en),
    .mbist_go(j_go), .tile_sel(j_sel), .tile_dis(j_dis), .mb_done(mb_done_t), .mb_fail(mb_fail_t), .mb_addr(mb_addr_t));
  // while the TAP is held in reset (trst_n = 0, as on boards and tops without JTAG) its controls are forced to 0
  // before the synchroniser, so the clk domain never sees TAP flip-flops that have not been reset
  xcry_sync2 #(.W(1 + 5 + NT)) s_in (.clk(clk), .rst(rst), .d(trst_n ? {j_go, j_sel, j_dis} : {(1 + 5 + NT){1'b0}}),
    .q({go_s, sel_s, jdis_s}));
  xcry_sync2 #(.W(2 * NT + 36)) s_out (.clk(tck), .rst(1'b0), .d({mb_done, mb_fail, mb_res[sel_s*36 +: 36]}),
    .q({mb_done_t, mb_fail_t, mb_addr_t}));
  reg go_d; always @(posedge clk) go_d <= rst ? 1'b0 : go_s;
  wire mb_start = go_s && !go_d;                        // rising edge of mbist_go
  wire [NT-1:0] dis = fuse_dis | jdis_s;                 // tiles switched off (fuses or JTAG)
  wire [NT-1:0] run_e = test_mode ? {NT{1'b0}} : run & ~dis;
  // scan_en drives nothing in RTL: the DFT tool connects it to the scan flip-flops it inserts
  wire unused_scan_en = scan_en;
  // ---------------- meshes
  wire [NT*FD-1:0] dti, dto; wire [NT-1:0] dtiv, dtir, dtov, dtor;
  wire [NT*FR-1:0] qti, qto; wire [NT-1:0] qtiv, qtir, qtov, qtor;
  wire [NT*FA-1:0] kti, kto; wire [NT-1:0] ktiv, ktir, ktov, ktor;
  wire [2*COLS*FD-1:0] dei, deo; wire [2*COLS-1:0] deiv, deir, deov, deor;
  wire [2*COLS*FR-1:0] qei, qeo; wire [2*COLS-1:0] qeiv, qeir, qeov, qeor;
  wire [2*COLS*FA-1:0] kei, keo; wire [2*COLS-1:0] keiv, keir, keov, keor;
  xcry_noc #(.W(WD), .COLS(COLS), .ROWS(ROWS)) nd (.clk(clk), .rst(rst), .t_in(dti), .t_in_v(dtiv), .t_in_r(dtir),
    .t_out(dto), .t_out_v(dtov), .t_out_r(dtor), .e_in(dei), .e_in_v(deiv), .e_in_r(deir), .e_out(deo),
    .e_out_v(deov), .e_out_r(deor));
  xcry_noc #(.W(WR), .COLS(COLS), .ROWS(ROWS)) nq (.clk(clk), .rst(rst), .t_in(qti), .t_in_v(qtiv), .t_in_r(qtir),
    .t_out(qto), .t_out_v(qtov), .t_out_r(qtor), .e_in(qei), .e_in_v(qeiv), .e_in_r(qeir), .e_out(qeo),
    .e_out_v(qeov), .e_out_r(qeor));
  xcry_noc #(.W(WA), .COLS(COLS), .ROWS(ROWS)) nk (.clk(clk), .rst(rst), .t_in(kti), .t_in_v(ktiv), .t_in_r(ktir),
    .t_out(kto), .t_out_v(ktov), .t_out_r(ktor), .e_in(kei), .e_in_v(keiv), .e_in_r(keir), .e_out(keo),
    .e_out_v(keov), .e_out_r(keor));
  // ---------------- LPDDR5X controller ports (north row: k = 0..3, south row: k = 4..7)
  genvar g, e;
  // P-019: reset of the controller side, brought into mc_clk (single bit, xcry_sync2); rst must last >= 3 mc_clk cycles
  wire mc_rst;
  generate if (MC_ASYNC) begin : mcr
    xcry_sync2 #(.W(1)) s_mcrst (.clk(mc_clk), .rst(1'b0), .d(rst), .q(mc_rst));
  end else begin : mcr0
    assign mc_rst = rst;
  end endgenerate
  wire mck = MC_ASYNC ? mc_clk : clk;                     // clock of the controller side
  generate for (e = 0; e < 2 * COLS; e = e + 1) begin : eg
    localparam C = e % COLS, NORTH = e < COLS;
    localparam KI = (C == 0) ? 0 : (C == 2) ? 1 : (C == 3) ? 2 : (C == 5) ? 3 : -1;
    if (KI >= 0) begin : cp
      // controller-side view of the edge port (c_*): in mc_clk when MC_ASYNC, else the mesh signals themselves
      wire [FD-1:0] c_di, c_do; wire c_div, c_dir, c_dov, c_dor;
      wire [FR-1:0] c_qi; wire c_qiv, c_qir;
      wire [FA-1:0] c_ko; wire c_kov, c_kor;
      if (MC_ASYNC) begin : x
        // P-019: the four streams of the port cross through xcry_afifo (depth 4)
        xcry_afifo #(.W(FD), .AW(2)) f_di (.wclk(clk), .wrst(rst), .w_valid(deov[e]), .w_data(deo[e*FD +: FD]),
          .w_ready(deor[e]), .rclk(mc_clk), .rrst(mc_rst), .r_valid(c_div), .r_data(c_di), .r_ready(c_dir));
        xcry_afifo #(.W(FD), .AW(2)) f_do (.wclk(mc_clk), .wrst(mc_rst), .w_valid(c_dov), .w_data(c_do),
          .w_ready(c_dor), .rclk(clk), .rrst(rst), .r_valid(deiv[e]), .r_data(dei[e*FD +: FD]), .r_ready(deir[e]));
        xcry_afifo #(.W(FR), .AW(2)) f_qi (.wclk(clk), .wrst(rst), .w_valid(qeov[e]), .w_data(qeo[e*FR +: FR]),
          .w_ready(qeor[e]), .rclk(mc_clk), .rrst(mc_rst), .r_valid(c_qiv), .r_data(c_qi), .r_ready(c_qir));
        xcry_afifo #(.W(FA), .AW(2)) f_ko (.wclk(mc_clk), .wrst(mc_rst), .w_valid(c_kov), .w_data(c_ko),
          .w_ready(c_kor), .rclk(clk), .rrst(rst), .r_valid(keiv[e]), .r_data(kei[e*FA +: FA]), .r_ready(keir[e]));
      end else begin : d
        assign c_di = deo[e*FD +: FD]; assign c_div = deov[e]; assign deor[e] = c_dir;
        assign dei[e*FD +: FD] = c_do; assign deiv[e] = c_dov; assign c_dor = deir[e];
        assign c_qi = qeo[e*FR +: FR]; assign c_qiv = qeov[e]; assign qeor[e] = c_qir;
        assign kei[e*FA +: FA] = c_ko; assign keiv[e] = c_kov; assign c_kor = keir[e];
      end
      if (MC_STUB) begin : mc
        xcry_mc_stub #(.NT(NT), .K(NORTH ? KI : KI + 4), .SIZE(MCSIZE), .LAT(MC_LAT)) m (.clk(mck), .rst(mc_rst),
          .d_in(c_di), .d_in_v(c_div), .d_in_r(c_dir), .d_out(c_do), .d_out_v(c_dov), .d_out_r(c_dor),
          .q_in(c_qi), .q_in_v(c_qiv), .q_in_r(c_qir), .k_out(c_ko), .k_out_v(c_kov), .k_out_r(c_kor), .dump(mc_dump));
      end else begin : port
        localparam K = NORTH ? KI : KI + 4;
        assign mc_d_in[K*FD +: FD] = c_di; assign mc_d_in_v[K] = c_div; assign c_dir = mc_d_in_r[K];
        assign c_do = mc_d_out[K*FD +: FD]; assign c_dov = mc_d_out_v[K]; assign mc_d_out_r[K] = c_dor;
        assign mc_q_in[K*FR +: FR] = c_qi; assign mc_q_in_v[K] = c_qiv; assign c_qir = mc_q_in_r[K];
        assign c_ko = mc_k_out[K*FA +: FA]; assign c_kov = mc_k_out_v[K]; assign mc_k_out_r[K] = c_kor;
      end
    end else begin : none
      assign dei[e*FD +: FD] = 0; assign deiv[e] = 0; assign deor[e] = 1'b1;
      assign qeor[e] = 1'b1; assign kei[e*FA +: FA] = 0; assign keiv[e] = 0;
    end
    assign qei[e*FR +: FR] = 0; assign qeiv[e] = 0; assign keor[e] = 1'b1;
  end endgenerate
  // ---------------- task 68: SEM.SIGNAL.R and BAR sideband. Remote signals are registered once and seen by all
  // tiles (each adds those aimed at it). Barrier: tile g is released when every tile of its mask waits at BAR
  // with the same mask; all members get bar_go in the same cycle (registered), so the barrier is reusable.
  wire [NT-1:0] srv, brq; wire [NT*5-1:0] srt, srs; wire [NT*32-1:0] bmk;
  reg [NT-1:0] rsv; reg [NT*5-1:0] rst_, rss; reg [NT-1:0] bgo; reg [NT-1:0] bok;
  integer bi, bj;
  always @* begin
    bok = 0;
    for (bi = 0; bi < NT; bi = bi + 1) begin
      bok[bi] = brq[bi];
      for (bj = 0; bj < NT; bj = bj + 1)
        if (bmk[bi*32 + bj] && !(brq[bj] && bmk[bj*32 +: 32] == bmk[bi*32 +: 32])) bok[bi] = 1'b0;
    end
  end
  always @(posedge clk)
    if (rst) begin rsv <= 0; bgo <= 0; end
    else begin rsv <= srv & run; rst_ <= srt; rss <= srs; bgo <= bok & ~bgo; end
  // ---------------- tiles
  wire [NT-1:0] hg, hr; wire [NT*512-1:0] hd;
  reg rd_pend; reg [4:0] rd_tile;
  assign h_ready = !h_valid || h_sel != 1 || hg[h_tile];
  always @(posedge clk) begin
    if (h_valid && !h_we && h_sel == 1 && hg[h_tile]) begin rd_pend <= 1'b1; rd_tile <= h_tile; end
    else rd_pend <= 1'b0;
  end
  always @* begin h_rdata = hd[rd_tile*512 +: 512]; end
  assign h_rvalid = rd_pend && hr[rd_tile];
  generate if (MC_STUB) begin : nomc
    assign mc_d_in = 0; assign mc_d_in_v = 0; assign mc_d_out_r = 0; assign mc_q_in = 0; assign mc_q_in_v = 0;
    assign mc_k_out_r = 0;
  end endgenerate
  generate for (g = 0; g < NT; g = g + 1) begin : tile
    localparam F = (FULL >> g) & 1, FM = F & ((MXM >> g) & 1);
    if (((PRESENT >> g) & 1) == 0) begin : empty
      assign hg[g] = 1'b1; assign hr[g] = 1'b0; assign hd[g*512 +: 512] = 0;
      assign dti[g*FD +: FD] = 0; assign dtiv[g] = 0; assign dtor[g] = 1'b1; assign qti[g*FR +: FR] = 0;
      assign qtiv[g] = 0; assign qtor[g] = 1'b1; assign kti[g*FA +: FA] = 0; assign ktiv[g] = 0; assign ktor[g] = 1'b1;
      assign halted[g] = 1'b1; assign busy[g] = 1'b0; assign trap[g] = 1'b0;
      assign srv[g] = 1'b0; assign srt[g*5 +: 5] = 0; assign srs[g*5 +: 5] = 0; assign brq[g] = 1'b0; assign bmk[g*32 +: 32] = 0;
      assign mb_busy[g] = 1'b0; assign mb_done[g] = 1'b0; assign mb_fail[g] = 1'b0; assign mb_res[g*36 +: 36] = 0;
    end else begin : on
    wire tv; wire [7:0] tc; wire [31:0] pc;
    // P-018: a disabled tile sends nothing and sinks what it receives
    wire t_dv, t_dr, t_qv, t_qr, t_kv, t_kr, t_hl, t_by, t_sv, t_bq;
    assign dtiv[g] = t_dv & ~dis[g]; assign dtor[g] = t_dr | dis[g]; assign qtiv[g] = t_qv & ~dis[g];
    assign qtor[g] = t_qr | dis[g]; assign ktiv[g] = t_kv & ~dis[g]; assign ktor[g] = t_kr | dis[g];
    assign halted[g] = t_hl | dis[g]; assign busy[g] = t_by & ~dis[g]; assign srv[g] = t_sv & ~dis[g];
    assign brq[g] = t_bq & ~dis[g];
    xcry_tile #(.TILE(g), .NT(NT), .NMX(FM ? NMX : 0), .VPU(F), .STU(F), .DEPTH(DEPTH), .REV(F ? REV : 0)) t (.clk(clk), .rst(rst),
      .run(run_e[g]), .h_im_we(h_valid && h_we && h_sel == 0 && h_tile == g), .h_im_addr(h_addr), .h_im_data(h_wdata[31:0]),
      .h_req(h_valid && h_sel == 1 && h_tile == g), .h_we(h_we), .h_addr(h_addr), .h_wdata(h_wdata),
      .h_gnt(hg[g]), .h_rvalid(hr[g]), .h_rdata(hd[g*512 +: 512]),
      .d_out(dti[g*FD +: FD]), .d_out_v(t_dv), .d_out_r(dtir[g]), .d_in(dto[g*FD +: FD]), .d_in_v(dtov[g] & ~dis[g]),
      .d_in_r(t_dr), .q_out(qti[g*FR +: FR]), .q_out_v(t_qv), .q_out_r(qtir[g]), .q_in(qto[g*FR +: FR]),
      .q_in_v(qtov[g] & ~dis[g]), .q_in_r(t_qr), .k_out(kti[g*FA +: FA]), .k_out_v(t_kv), .k_out_r(ktir[g]),
      .k_in(kto[g*FA +: FA]), .k_in_v(ktov[g] & ~dis[g]), .k_in_r(t_kr), .cyc(cyc), .sr_v(t_sv), .sr_t(srt[g*5 +: 5]),
      .sr_s(srs[g*5 +: 5]), .rs_v(rsv), .rs_t(rst_), .rs_s(rss), .bar_req(t_bq), .bar_mask(bmk[g*32 +: 32]),
      .bar_go(bgo[g]), .halted(t_hl), .busy(t_by),
      .trap_v(tv), .trap_code(tc), .pc(pc), .mbist_start(mb_start & ~run_e[g]), .mbist_busy(mb_busy[g]),
      .mbist_done(mb_done[g]), .mbist_fail(mb_fail[g]), .mbist_res(mb_res[g*36 +: 36]));
    reg tr; always @(posedge clk) if (rst || !run_e[g]) tr <= 0; else if (tv) tr <= 1'b1;
    assign trap[g] = tr;
`ifndef SYNTHESIS
    always @(posedge clk) if (tv) $display("TRAP tile %0d code %02x pc %0d", g, tc, pc);
`endif
    end
  end endgenerate
endmodule
