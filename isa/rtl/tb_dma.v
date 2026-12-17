// Testbench for xcry_dma + xcry_nif + xcry_noc (tasks 20e / 20f): NT tiles (SRAM, DMA, network interface,
// 32 semaphores), the data / request / acknowledgement meshes and 8 LPDDR5X controller stubs.
// Inputs: init.hex  {tile[7:0], line[23:0], data[511:0]} lines to preload (count in +NINIT);
//         ord.hex   per tile NORD entries of 6 x 128 bits: {op, w, s, mcast}, src td, dst td, tab td, pos td, cos / sin td
//                   (pos and cos / sin only for DMA.ROPE / DMA.ROPE2, task 85: REV = 1, LANES, WB of xcry_rope);
//         mcK.hex   LPDDR5X image of controller K (bytes);  dump.hex {tile, line} lines to dump (+NDUMP).
// Outputs: out.hex (dumped lines), mcK_out.hex, CYCLES, per-tile end cycle of the last order.
`timescale 1ns/1ps
module tb_dma;
  parameter NT = 24, COLS = 6, ROWS = 4, DEPTH = 64, NORD = 16, MCSIZE = 65536, NINITMAX = 8192, LAT = 0;
  parameter REV = 0, LANES = 16, WB = 64;
  localparam NW = 6;                         // 128-bit words per order
  localparam WD = 1596, WR = 124, WA = 8, FD = WD + NT + 1, FR = WR + NT + 1, FA = WA + NT + 1, LW = 512;
  reg clk = 0, rst = 1, dump = 0;
  always #1 clk = ~clk;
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
  // ---------------- LPDDR5X controllers on the edges (columns 0, 2, 3, 5; k < 4 north)
  genvar g, e;
  generate for (e = 0; e < 2 * COLS; e = e + 1) begin : eg
    localparam C = e % COLS, NORTH = e < COLS;
    localparam KI = (C == 0) ? 0 : (C == 2) ? 1 : (C == 3) ? 2 : (C == 5) ? 3 : -1;
    if (KI >= 0) begin : mc
      xcry_mc_stub #(.NT(NT), .K(NORTH ? KI : KI + 4), .SIZE(MCSIZE), .LAT(LAT)) m (.clk(clk), .rst(rst),
        .d_in(deo[e*FD +: FD]), .d_in_v(deov[e]), .d_in_r(deor[e]), .d_out(dei[e*FD +: FD]), .d_out_v(deiv[e]),
        .d_out_r(deir[e]), .q_in(qeo[e*FR +: FR]), .q_in_v(qeov[e]), .q_in_r(qeor[e]),
        .k_out(kei[e*FA +: FA]), .k_out_v(keiv[e]), .k_out_r(keir[e]), .dump(dump));
    end else begin : none
      assign dei[e*FD +: FD] = 0; assign deiv[e] = 0; assign deor[e] = 1'b1;
      assign qeor[e] = 1'b1; assign kei[e*FA +: FA] = 0; assign keiv[e] = 0;
    end
    assign qei[e*FR +: FR] = 0; assign qeiv[e] = 0; assign keor[e] = 1'b1;
  end endgenerate
  // ---------------- tiles
  reg [127:0] ORD [0:NT*NORD*NW-1];
  reg tb_req [0:NT-1]; reg tb_we [0:NT-1]; reg [31:0] tb_addr [0:NT-1]; reg [LW-1:0] tb_wdata [0:NT-1];
  wire tb_gnt [0:NT-1]; wire [LW-1:0] tb_rdata [0:NT-1];
  integer nord [0:NT-1]; integer endc [0:NT-1]; integer cyc;
  wire [NT-1:0] tbusy;
  generate for (g = 0; g < NT; g = g + 1) begin : tile
    // SRAM ports: 0..2 DMA read, 3..6 NIF write, 7..9 NIF read, 10 testbench
    wire [10:0] req, we, gnt, rv; wire [11*32-1:0] addr; wire [11*LW-1:0] wdata, rdata; wire [11*64-1:0] wbe;
    wire [2:0] dreq; wire [95:0] daddr; wire [6:0] nreq, nwe; wire [223:0] naddr; wire [3583:0] nwdata; wire [447:0] nwbe;
    assign req = {tb_req[g], nreq, dreq}; assign we = {tb_we[g], nwe, 3'b0};
    assign addr = {tb_addr[g], naddr, daddr}; assign wdata = {tb_wdata[g], nwdata, 1536'd0};
    assign wbe = {64'hFFFFFFFFFFFFFFFF, nwbe, 192'd0};
    assign tb_gnt[g] = gnt[10]; assign tb_rdata[g] = rdata[10*LW +: LW];
    xcry_sram #(.P(11), .NB(32), .DEPTH(DEPTH)) sram (.clk(clk), .rst(rst), .req(req), .we(we), .addr(addr),
      .wdata(wdata), .wbe(wbe), .gnt(gnt), .rvalid(rv), .rdata(rdata), .hpm7());
    // DMA
    reg ov; reg [2:0] oop; reg [127:0] osrc, odst, otab, opos, ocs; reg [NT-1:0] omc; reg [3:0] ow; reg [4:0] os;
    wire ordy, want, grant, dv, tv; wire [3:0] wsem; wire [4:0] ds; wire [7:0] tc; wire [8:0] ackb; wire [53:0] sinkw;
    wire [FD-1:0] dd; wire ddv, ddr; wire [FR-1:0] dq; wire dqv, dqr; wire dbusy; wire [63:0] moved;
    xcry_dma #(.NT(NT), .ME(g), .REV(REV), .LANES(LANES), .WB(WB)) dma (.clk(clk), .rst(rst), .ord_valid(ov), .ord_ready(ordy), .ord_op(oop),
      .ord_src(osrc), .ord_dst(odst), .ord_tab(otab), .ord_mc(omc), .ord_w(ow), .ord_s(os), .ord_pos(opos), .ord_cs(ocs), .sw_want(want),
      .sw_sem(wsem), .sw_grant(grant), .done_v(dv), .done_s(ds), .trap_v(tv), .trap_code(tc), .d_out(dd),
      .d_out_v(ddv), .d_out_r(ddr), .q_out(dq), .q_out_v(dqv), .q_out_r(dqr), .ack_bytes(ackb), .sink_w(sinkw), .m_req(dreq),
      .m_addr(daddr), .m_gnt(gnt[2:0]), .m_rvalid(rv[2:0]), .m_rdata(rdata[1535:0]), .busy(dbusy), .bytes_moved(moved));
    wire nsv; wire [4:0] nss;
    xcry_nif #(.NT(NT)) nif (.clk(clk), .rst(rst), .d_out(dti[g*FD +: FD]), .d_out_v(dtiv[g]), .d_out_r(dtir[g]),
      .d_in(dto[g*FD +: FD]), .d_in_v(dtov[g]), .d_in_r(dtor[g]), .q_out(qti[g*FR +: FR]), .q_out_v(qtiv[g]),
      .q_out_r(qtir[g]), .q_in(qto[g*FR +: FR]), .q_in_v(qtov[g]), .q_in_r(qtor[g]), .k_out(kti[g*FA +: FA]),
      .k_out_v(ktiv[g]), .k_out_r(ktir[g]), .k_in(kto[g*FA +: FA]), .k_in_v(ktov[g]), .k_in_r(ktor[g]),
      .dma_d(dd), .dma_d_v(ddv), .dma_d_r(ddr), .dma_q(dq), .dma_q_v(dqv), .dma_q_r(dqr), .ack_bytes(ackb), .sink_w(sinkw),
      .sem_v(nsv), .sem_s(nss), .m_req(nreq), .m_we(nwe), .m_addr(naddr), .m_wdata(nwdata), .m_wbe(nwbe),
      .m_gnt(gnt[9:3]), .m_rvalid(rv[9:3]), .m_rdata(rdata[10*LW-1:3*LW]));
    // semaphores and in-order issue
    integer sem [0:31]; integer oi, q;
    assign grant = wsem == 0 || sem[wsem] > 0;
    assign tbusy[g] = dbusy || ov;
    always @(posedge clk) if (!rst) begin
      if (want && grant && wsem != 0) sem[wsem] = sem[wsem] - 1;
      if (dv) sem[ds] = sem[ds] + 1;
      if (nsv) sem[nss] = sem[nss] + 1;
      if (tv) $display("TRAP tile %0d %02x", g, tc);
      if (dbusy) endc[g] = cyc;
    end
    always @(posedge clk) begin
      if (rst) begin ov <= 0; oi = 0; for (q = 0; q < 32; q = q + 1) sem[q] = 0; end
      else begin
        if (ov && ordy) oi = oi + 1;
        if (oi < nord[g] && !(ov && ordy && oi >= nord[g])) begin
          ov <= 1'b1;
          {oop, ow, os, omc} <= ORD[(g*NORD + oi)*NW][3+4+5+NT-1:0];
          osrc <= ORD[(g*NORD + oi)*NW + 1]; odst <= ORD[(g*NORD + oi)*NW + 2]; otab <= ORD[(g*NORD + oi)*NW + 3];
          opos <= ORD[(g*NORD + oi)*NW + 4]; ocs <= ORD[(g*NORD + oi)*NW + 5];
        end else ov <= 1'b0;
      end
    end
  end endgenerate
  // ---------------- task 85: where tile 0 spends the cycles of a DMA.ROPE / ROPE2: pass A / A2 copy, then the
  // rotation engine (pass B), whose three stages overlap: cycles with the read stage fetching, the lanes rotating and
  // the write stage sending a chunk
  // rc_st: cycle the engine first starts, counted from the order (start delay of DMA.ROPE / ROPE2, -1 if it never
  // runs; results/rope_start.md)
  integer rc_pa, rc_en, rc_rd, rc_ln, rc_wr, rc_st;
  generate if (REV != 0) begin : rcnt
    always @(posedge clk) if (!rst && cyc > 0) begin
      if (tile[0].dma.r_busy && rc_st < 0) rc_st = cyc;
      if (tile[0].dbusy && !tile[0].dma.r_busy) rc_pa = rc_pa + 1;
      if (tile[0].dma.r_busy) rc_en = rc_en + 1;
      if (tile[0].dma.g_rope.rope.rdo && !tile[0].dma.g_rope.rope.all_got) rc_rd = rc_rd + 1;
      if (tile[0].dma.g_rope.rope.ca && !tile[0].dma.g_rope.rope.cfin) rc_ln = rc_ln + 1;
      if (tile[0].dma.g_rope.rope.wa) rc_wr = rc_wr + 1;
    end
  end endgenerate
  // ---------------- run
  reg [543:0] INIT [0:NINITMAX-1]; reg [31:0] DUMP [0:NINITMAX-1];
  integer ninit, ndump, i, t, f, idle, any, maxc;
  reg [7:0] tt; reg [23:0] ll;
  always @(posedge clk) cyc = cyc + 1;
  task access(input integer tl, input w, input [31:0] a, input [LW-1:0] d);
    integer z;
    begin
      for (z = 0; z < NT; z = z + 1) tb_req[z] = 0;
      tb_req[tl] = 1; tb_we[tl] = w; tb_addr[tl] = a; tb_wdata[tl] = d;
      @(posedge clk); #0.1;
      while (!tb_gnt[tl]) begin @(posedge clk); #0.1; end
      @(posedge clk); #0.1;
      tb_req[tl] = 0;
    end
  endtask
  initial begin
    cyc = 0; rc_pa = 0; rc_en = 0; rc_rd = 0; rc_ln = 0; rc_wr = 0; rc_st = -1;
    for (t = 0; t < NT; t = t + 1) begin tb_req[t] = 0; tb_we[t] = 0; tb_addr[t] = 0; tb_wdata[t] = 0; nord[t] = 0; endc[t] = 0; end
    if (!$value$plusargs("NINIT=%d", ninit)) ninit = 0;
    if (!$value$plusargs("NDUMP=%d", ndump)) ndump = 0;
    $readmemh("init.hex", INIT); $readmemh("dump.hex", DUMP); $readmemh("ord.hex", ORD);
    for (t = 0; t < NT; t = t + 1) nord[t] = ORD[t*NORD*NW][127:96];
    repeat (3) @(negedge clk); rst = 0;
    for (t = 0; t < NT; t = t + 1) nord[t] = 0;          // hold the orders until the image is loaded
    for (i = 0; i < ninit; i = i + 1) access(INIT[i][543:536], 1, INIT[i][535:512], INIT[i][511:0]);
    @(negedge clk);
    cyc = 0;
    for (t = 0; t < NT; t = t + 1) nord[t] = ORD[t*NORD*NW][127:96];
    idle = 0;
    if (!$value$plusargs("MAXC=%d", maxc)) maxc = 100000;
    while (idle < 20 && cyc < maxc) begin
      @(negedge clk);
      any = |tbusy;
      idle = any ? 0 : idle + 1;
    end
    $display("CYCLES %0d", cyc - 20);
    if (REV != 0) $display("ROPE0 %0d %0d %0d %0d %0d %0d", rc_pa, rc_en, rc_rd, rc_ln, rc_wr, rc_st);
    for (t = 0; t < NT; t = t + 1) if (nord[t]) $display("END %0d %0d", t, endc[t]);
    f = $fopen("out.hex", "w");
    for (i = 0; i < ndump; i = i + 1) begin
      access(DUMP[i][31:24], 0, DUMP[i][23:0], 0);
      $fwrite(f, "%0128x\n", tb_rdata[DUMP[i][31:24]]);
    end
    $fclose(f);
    dump = 1; #1;
    $finish;
  end
endmodule
