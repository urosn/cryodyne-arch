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
module xcry_chip #(parameter COLS = 6, parameter ROWS = 4, parameter [63:0] FULL = 64'hFFFFFF, parameter NMX = 1,
                   parameter [63:0] PRESENT = 64'hFFFFFF, parameter MC_STUB = 1, parameter MC_LAT = 0,
                   parameter MCSIZE = 65536, parameter DEPTH = 1280, parameter [63:0] MXM = 64'hFFFFFF, parameter REV = 0) (
  input clk, input rst,
  input h_valid, input h_we, input [1:0] h_sel, input [4:0] h_tile, input [31:0] h_addr, input [511:0] h_wdata,
  output h_ready, output h_rvalid, output reg [511:0] h_rdata,
  output [COLS*ROWS-1:0] halted, output [COLS*ROWS-1:0] busy, output [COLS*ROWS-1:0] trap, output [63:0] cycles,
  input mc_dump,
  // LPDDR5X controller ports k = 0..7 when MC_STUB = 0 (data flits in / out, read requests, acknowledgements)
  output [8*(1597+COLS*ROWS)-1:0] mc_d_in, output [7:0] mc_d_in_v, input [7:0] mc_d_in_r,
  input [8*(1597+COLS*ROWS)-1:0] mc_d_out, input [7:0] mc_d_out_v, output [7:0] mc_d_out_r,
  output [8*(125+COLS*ROWS)-1:0] mc_q_in, output [7:0] mc_q_in_v, input [7:0] mc_q_in_r,
  input [8*(9+COLS*ROWS)-1:0] mc_k_out, input [7:0] mc_k_out_v, output [7:0] mc_k_out_r
);
// MXM: of the FULL tiles, those that carry MX0 (the 4-tile V80 build fits two 64 x 64 arrays, see fpga/README.md).
// PRESENT: tiles that exist (the 4-tile FPGA build keeps the 6 x 4 mesh and leaves 20 tile slots empty).
  localparam NT = COLS * ROWS, WD = 1596, WR = 124, WA = 8, FD = WD + NT + 1, FR = WR + NT + 1, FA = WA + NT + 1;
  reg [63:0] cyc; always @(posedge clk) cyc <= rst ? 64'd0 : cyc + 1; assign cycles = cyc;
  reg [NT-1:0] run;
  always @(posedge clk) if (rst) run <= 0; else if (h_valid && h_we && h_sel == 2) run <= h_wdata[NT-1:0];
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
  generate for (e = 0; e < 2 * COLS; e = e + 1) begin : eg
    localparam C = e % COLS, NORTH = e < COLS;
    localparam KI = (C == 0) ? 0 : (C == 2) ? 1 : (C == 3) ? 2 : (C == 5) ? 3 : -1;
    if (KI >= 0 && MC_STUB) begin : mc
      xcry_mc_stub #(.NT(NT), .K(NORTH ? KI : KI + 4), .SIZE(MCSIZE), .LAT(MC_LAT)) m (.clk(clk), .rst(rst),
        .d_in(deo[e*FD +: FD]), .d_in_v(deov[e]), .d_in_r(deor[e]), .d_out(dei[e*FD +: FD]), .d_out_v(deiv[e]),
        .d_out_r(deir[e]), .q_in(qeo[e*FR +: FR]), .q_in_v(qeov[e]), .q_in_r(qeor[e]),
        .k_out(kei[e*FA +: FA]), .k_out_v(keiv[e]), .k_out_r(keir[e]), .dump(mc_dump));
    end else if (KI >= 0) begin : port
      localparam K = NORTH ? KI : KI + 4;
      assign mc_d_in[K*FD +: FD] = deo[e*FD +: FD]; assign mc_d_in_v[K] = deov[e]; assign deor[e] = mc_d_in_r[K];
      assign dei[e*FD +: FD] = mc_d_out[K*FD +: FD]; assign deiv[e] = mc_d_out_v[K]; assign mc_d_out_r[K] = deir[e];
      assign mc_q_in[K*FR +: FR] = qeo[e*FR +: FR]; assign mc_q_in_v[K] = qeov[e]; assign qeor[e] = mc_q_in_r[K];
      assign kei[e*FA +: FA] = mc_k_out[K*FA +: FA]; assign keiv[e] = mc_k_out_v[K]; assign mc_k_out_r[K] = keir[e];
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
    end else begin : on
    wire tv; wire [7:0] tc; wire [31:0] pc;
    xcry_tile #(.TILE(g), .NT(NT), .NMX(FM ? NMX : 0), .VPU(F), .STU(F), .DEPTH(DEPTH), .REV(F ? REV : 0)) t (.clk(clk), .rst(rst),
      .run(run[g]), .h_im_we(h_valid && h_we && h_sel == 0 && h_tile == g), .h_im_addr(h_addr), .h_im_data(h_wdata[31:0]),
      .h_req(h_valid && h_sel == 1 && h_tile == g), .h_we(h_we), .h_addr(h_addr), .h_wdata(h_wdata),
      .h_gnt(hg[g]), .h_rvalid(hr[g]), .h_rdata(hd[g*512 +: 512]),
      .d_out(dti[g*FD +: FD]), .d_out_v(dtiv[g]), .d_out_r(dtir[g]), .d_in(dto[g*FD +: FD]), .d_in_v(dtov[g]),
      .d_in_r(dtor[g]), .q_out(qti[g*FR +: FR]), .q_out_v(qtiv[g]), .q_out_r(qtir[g]), .q_in(qto[g*FR +: FR]),
      .q_in_v(qtov[g]), .q_in_r(qtor[g]), .k_out(kti[g*FA +: FA]), .k_out_v(ktiv[g]), .k_out_r(ktir[g]),
      .k_in(kto[g*FA +: FA]), .k_in_v(ktov[g]), .k_in_r(ktor[g]), .cyc(cyc), .sr_v(srv[g]), .sr_t(srt[g*5 +: 5]),
      .sr_s(srs[g*5 +: 5]), .rs_v(rsv), .rs_t(rst_), .rs_s(rss), .bar_req(brq[g]), .bar_mask(bmk[g*32 +: 32]),
      .bar_go(bgo[g]), .halted(halted[g]), .busy(busy[g]),
      .trap_v(tv), .trap_code(tc), .pc(pc));
    reg tr; always @(posedge clk) if (rst || !run[g]) tr <= 0; else if (tv) tr <= 1'b1;
    assign trap[g] = tr;
`ifndef SYNTHESIS
    always @(posedge clk) if (tv) $display("TRAP tile %0d code %02x pc %0d", g, tc, pc);
`endif
    end
  end endgenerate
endmodule
