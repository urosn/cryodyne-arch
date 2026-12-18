// Xcry 0.3.7 RTL (task 20i): one tile = core with the Xcry decoder, MX unit(s), VPU, STU, DMA, network
// interface, 32 semaphores and the banked SRAM.
// Parameters NMX (0, 1, 2 MX units), VPU, STU (0 / 1) build reduced tiles for simulation and the FPGA (20l).
// SRAM ports: MX0 0..2, MX1 3..5, DMA 6..8, NIF 9..15 (4 write, 3 read), VPU 16..17, STU 18..19, core 20,
// host 21 (chip controller / PCIe: loads and dumps), MX0 / MX1 second drain write port 22 / 23 (D-017: 128 B a
// cycle). Absent units leave their ports idle.
// Semaphores (8-bit counters, sem0 = always free): a unit's queue head waiting on w takes one when it starts;
// grants in a fixed order per cycle (MX0 main, MX0 drain, MX1 main, MX1 drain, DMA, STU, core).
module xcry_tile #(parameter [4:0] TILE = 0, parameter NT = 24, parameter NMX = 1, parameter VPU = 1, parameter STU = 1,
                   parameter DEPTH = 1280, parameter IMW = 1024, parameter REV = 0) (
  input clk, input rst, input run,                       // run = 0 holds the core in reset (loading)
  // host port (chip controller): instruction memory and SRAM lines
  input h_im_we, input [31:0] h_im_addr, input [31:0] h_im_data,
  input h_req, input h_we, input [31:0] h_addr, input [511:0] h_wdata, output h_gnt, output h_rvalid, output [511:0] h_rdata,
  // meshes (local ports): data, request, acknowledgement
  output [1596+NT:0] d_out, output d_out_v, input d_out_r, input [1596+NT:0] d_in, input d_in_v, output d_in_r,
  output [124+NT:0] q_out, output q_out_v, input q_out_r, input [124+NT:0] q_in, input q_in_v, output q_in_r,
  output [8+NT:0] k_out, output k_out_v, input k_out_r, input [8+NT:0] k_in, input k_in_v, output k_in_r,
  input [63:0] cyc,
  // task 68: SEM.SIGNAL.R out (sr_*) and in (every tile's, rs_*), barrier
  output sr_v, output [4:0] sr_t, output [4:0] sr_s, input [NT-1:0] rs_v, input [NT*5-1:0] rs_t, input [NT*5-1:0] rs_s,
  output bar_req, output [31:0] bar_mask, input bar_go,
  output halted, output busy, output trap_v, output [7:0] trap_code, output [31:0] pc,
  // P-018: memory BIST of the tile SRAM (start honoured only while run = 0)
  input mbist_start, output mbist_busy, output mbist_done, output mbist_fail, output [35:0] mbist_res
);
  localparam P = 25, LW = 512;   // P-018: port 24 = MBIST controller
  // ---------------- SRAM
  wire [P-1:0] req, we, gnt, rv; wire [P*32-1:0] addr; wire [P*LW-1:0] wdata, rdata; wire [P*64-1:0] wbe;
  wire [63:0] hpm7;
  xcry_sram #(.P(P), .NB(32), .DEPTH(DEPTH)) sram (.clk(clk), .rst(rst), .req(req), .we(we), .addr(addr),
    .wdata(wdata), .wbe(wbe), .gnt(gnt), .rvalid(rv), .rdata(rdata), .hpm7(hpm7));
  assign req[21] = h_req; assign we[21] = h_we; assign addr[21*32 +: 32] = h_addr; assign wdata[21*LW +: LW] = h_wdata;
  assign wbe[21*64 +: 64] = {64{1'b1}}; assign h_gnt = gnt[21]; assign h_rvalid = rv[21]; assign h_rdata = rdata[21*LW +: LW];
  // P-018: MBIST controller on port 24; it may run only while the core and the units are held in reset
  wire [31:0] mb_fa; wire [3:0] mb_fe;
  xcry_mbist #(.NB(32), .DEPTH(DEPTH), .LW(LW)) mbist (.clk(clk), .rst(rst), .start(mbist_start), .enable(!run),
    .req(req[24]), .we(we[24]), .addr(addr[24*32 +: 32]), .wdata(wdata[24*LW +: LW]), .gnt(gnt[24]), .rvalid(rv[24]),
    .rdata(rdata[24*LW +: LW]), .busy(mbist_busy), .done(mbist_done), .fail(mbist_fail), .fail_addr(mb_fa), .fail_elem(mb_fe));
  assign wbe[24*64 +: 64] = {64{1'b1}}; assign mbist_res = {mb_fe, mb_fa};
  // ---------------- core
  wire c_rst = rst || !run;
  wire d_req, d_we, d_gnt, d_rv; wire [31:0] d_addr; wire [511:0] d_wdata, d_rdata; wire [63:0] d_wbe;
  assign req[20] = d_req; assign we[20] = d_we; assign addr[20*32 +: 32] = d_addr; assign wdata[20*LW +: LW] = d_wdata;
  assign wbe[20*64 +: 64] = d_wbe; assign d_gnt = gnt[20]; assign d_rv = rv[20]; assign d_rdata = rdata[20*LW +: LW];
  wire vtrap_v; wire [7:0] vtc;                         // 0.4.2: VPU trap code to the core
  wire v_valid, v_f3, v_done, v_wx, v_wf, v_trap; wire [6:0] v_f7; wire [4:0] v_rd, v_rs1, v_rs2;
  wire [31:0] v_xs1, v_xs2, v_fs1, v_res; wire [127:0] v_td;
  wire o_valid; wire [1:0] o_unit; wire [2:0] o_op, o_acc; wire [3:0] o_w; wire [4:0] o_s; wire [31:0] o_x, o_f;
  wire [6*128-1:0] o_td; wire [NT-1:0] o_mc; wire [3:0] o_ready;
  wire c_sw_req, c_sw_grant, c_sg_v; wire [4:0] c_sw_sem, c_sg_s;
  wire units_idle; wire c_trap; wire [7:0] c_tc;
  wire [63:0] mxbusy0, mxbusy1, dmab, stub, vpub;
  xcry_core #(.IMW(IMW), .TILE(TILE), .NT(NT), .REV(REV)) core (.clk(clk), .rst(c_rst), .im_we(h_im_we), .im_addr(h_im_addr),
    .im_data(h_im_data), .d_req(d_req), .d_we(d_we), .d_addr(d_addr), .d_wdata(d_wdata), .d_wbe(d_wbe),
    .d_gnt(d_gnt), .d_rvalid(d_rv), .d_rdata(d_rdata), .v_valid(v_valid), .v_f3(v_f3), .v_f7(v_f7), .v_rd(v_rd),
    .v_rs1(v_rs1), .v_rs2(v_rs2), .v_xs1(v_xs1), .v_xs2(v_xs2), .v_fs1(v_fs1), .v_td(v_td), .v_done(v_done),
    .v_wx(v_wx), .v_wf(v_wf), .v_res(v_res), .v_trap(v_trap), .v_trap_code(vtc), .o_valid(o_valid), .o_unit(o_unit), .o_op(o_op),
    .o_acc(o_acc), .o_w(o_w), .o_s(o_s), .o_x(o_x), .o_f(o_f), .o_td(o_td), .o_mc(o_mc), .o_ready(o_ready),
    .sw_req(c_sw_req), .sw_sem(c_sw_sem), .sw_grant(c_sw_grant), .sg_v(c_sg_v), .sg_s(c_sg_s),
    .units_idle(units_idle), .stu_idle(!sbusy), .sr_v(sr_v), .sr_t(sr_t), .sr_s(sr_s), .bar_req(bar_req),
    .bar_mask(bar_mask), .bar_go(bar_go), .cyc(cyc), .hpm7(hpm7), .mxbusy(mxbusy0), .dmabytes(dmab), .hpm3(mxbusy1),
    .hpm4(stub), .hpm5(vpub), .halted(halted), .trap_v(c_trap), .trap_code(c_tc), .pc(pc));
  // ---------------- semaphores
  reg [7:0] sem [0:31];
  wire [1:0] mw0, mw1; wire [7:0] ms0, ms1; reg [1:0] mg0, mg1;
  wire dw, sw; wire [3:0] ds, ss; reg dg, sg;
  wire [4:0] mdv0, mdv1; wire [24:0] mds0, mds1; wire ddv, sdv, nsv; wire [4:0] dds, sds, nss;
  reg [7:0] use_ [0:31]; integer k;
  reg cg;
  // a want on semaphore s is granted if sem[s] covers it and the wants granted before it this cycle
  always @* begin
    for (k = 0; k < 32; k = k + 1) use_[k] = 0;
    mg0 = 0; mg1 = 0; dg = 0; sg = 0; cg = 0;
    if (mw0[0]) begin if (ms0[3:0] == 0) mg0[0] = 1; else if (sem[ms0[3:0]] > use_[ms0[3:0]]) begin mg0[0] = 1; use_[ms0[3:0]] = use_[ms0[3:0]] + 1; end end
    if (mw0[1]) begin if (ms0[7:4] == 0) mg0[1] = 1; else if (sem[ms0[7:4]] > use_[ms0[7:4]]) begin mg0[1] = 1; use_[ms0[7:4]] = use_[ms0[7:4]] + 1; end end
    if (mw1[0]) begin if (ms1[3:0] == 0) mg1[0] = 1; else if (sem[ms1[3:0]] > use_[ms1[3:0]]) begin mg1[0] = 1; use_[ms1[3:0]] = use_[ms1[3:0]] + 1; end end
    if (mw1[1]) begin if (ms1[7:4] == 0) mg1[1] = 1; else if (sem[ms1[7:4]] > use_[ms1[7:4]]) begin mg1[1] = 1; use_[ms1[7:4]] = use_[ms1[7:4]] + 1; end end
    if (dw) begin if (ds == 0) dg = 1; else if (sem[ds] > use_[ds]) begin dg = 1; use_[ds] = use_[ds] + 1; end end
    if (sw) begin if (ss == 0) sg = 1; else if (sem[ss] > use_[ss]) begin sg = 1; use_[ss] = use_[ss] + 1; end end
    if (c_sw_req) begin if (sem[c_sw_sem] > use_[c_sw_sem]) begin cg = 1; use_[c_sw_sem] = use_[c_sw_sem] + 1; end end
  end
  assign c_sw_grant = cg;
  reg [7:0] add_ [0:31]; integer a;
  always @* begin
    for (a = 0; a < 32; a = a + 1) add_[a] = 0;
    for (a = 0; a < 5; a = a + 1) begin
      if (mdv0[a]) add_[mds0[a*5 +: 5]] = add_[mds0[a*5 +: 5]] + 1;
      if (mdv1[a]) add_[mds1[a*5 +: 5]] = add_[mds1[a*5 +: 5]] + 1;
    end
    if (ddv) add_[dds] = add_[dds] + 1;
    if (sdv) add_[sds] = add_[sds] + 1;
    if (nsv) add_[nss] = add_[nss] + 1;
    if (c_sg_v) add_[c_sg_s] = add_[c_sg_s] + 1;
    for (a = 0; a < NT; a = a + 1) if (rs_v[a] && rs_t[a*5 +: 5] == TILE) add_[rs_s[a*5 +: 5]] = add_[rs_s[a*5 +: 5]] + 1;
    add_[0] = 0;
  end
  integer z;
  always @(posedge clk)
    if (rst || !run) for (z = 0; z < 32; z = z + 1) sem[z] <= 0;
    else for (z = 1; z < 32; z = z + 1) sem[z] <= (sem[z] - use_[z] + add_[z] > 255) ? 8'd255 : sem[z] - use_[z] + add_[z];
  // ---------------- MX units
  wire [1:0] mxbusy; wire [1:0] mx_trap; wire [15:0] mx_tc;
  wire [1:0] mx_ready;
  genvar g;
  generate for (g = 0; g < 2; g = g + 1) begin : mx
    if (g < NMX) begin : on
      wire [3:0] mr, mw; wire [127:0] ma; wire [2047:0] md; wire [255:0] mb; wire [63:0] bc;
      wire [1:0] w_; wire [7:0] s_; wire [4:0] dv; wire [24:0] dsx; wire tv; wire [7:0] tc; wire by;
      xcry_mxu #(.N(64)) u (.clk(clk), .rst(c_rst), .ord_valid(o_valid && o_unit == g), .ord_ready(mx_ready[g]),
        .ord_op(o_op), .ord_acc(o_acc), .ord_td(o_td[127:0]), .ord_x(o_x), .ord_f(o_f), .ord_tdb(o_td[255:128]),
        .ord_tdc(o_td[383:256]), .ord_tdd(o_td[511:384]), .ord_w(o_w), .ord_s(o_s), .sw_want(w_), .sw_sem(s_),
        .sw_grant(g == 0 ? mg0 : mg1), .done_v(dv), .done_s(dsx), .trap_v(tv), .trap_code(tc), .m_req(mr),
        .m_we(mw), .m_addr(ma), .m_wdata(md), .m_wbe(mb), .m_gnt({gnt[22 + g], gnt[g*3 +: 3]}),
        .m_rvalid({rv[22 + g], rv[g*3 +: 3]}), .m_rdata({rdata[(22 + g)*LW +: LW], rdata[g*3*LW +: 3*LW]}), .busy(by), .st_busy_cycles(bc));
      assign req[g*3 +: 3] = mr[2:0]; assign we[g*3 +: 3] = mw[2:0]; assign addr[g*96 +: 96] = ma[95:0];
      assign wdata[g*3*LW +: 3*LW] = md[1535:0]; assign wbe[g*192 +: 192] = mb[191:0];
      assign req[22 + g] = mr[3]; assign we[22 + g] = mw[3]; assign addr[(22 + g)*32 +: 32] = ma[127:96];
      assign wdata[(22 + g)*LW +: LW] = md[2047:1536]; assign wbe[(22 + g)*64 +: 64] = mb[255:192];
      assign mxbusy[g] = by; assign mx_trap[g] = tv; assign mx_tc[g*8 +: 8] = tc;
      if (g == 0) begin : s0 assign mw0 = w_; assign ms0 = s_; assign mdv0 = dv; assign mds0 = dsx; assign mxbusy0 = bc; end
      else begin : s1 assign mw1 = w_; assign ms1 = s_; assign mdv1 = dv; assign mds1 = dsx; assign mxbusy1 = bc; end
    end else begin : off
      assign req[g*3 +: 3] = 0; assign we[g*3 +: 3] = 0; assign addr[g*96 +: 96] = 0;
      assign wdata[g*3*LW +: 3*LW] = 0; assign wbe[g*192 +: 192] = 0;
      assign req[22 + g] = 0; assign we[22 + g] = 0; assign addr[(22 + g)*32 +: 32] = 0;
      assign wdata[(22 + g)*LW +: LW] = 0; assign wbe[(22 + g)*64 +: 64] = 0;
      assign mxbusy[g] = 0; assign mx_trap[g] = 0; assign mx_tc[g*8 +: 8] = 0; assign mx_ready[g] = 1'b0;
      if (g == 0) begin : s0 assign mw0 = 0; assign ms0 = 0; assign mdv0 = 0; assign mds0 = 0; assign mxbusy0 = 0; end
      else begin : s1 assign mw1 = 0; assign ms1 = 0; assign mdv1 = 0; assign mds1 = 0; assign mxbusy1 = 0; end
    end
  end endgenerate
  // ---------------- DMA + network interface
  localparam FD = 1596 + NT + 1, FR = 124 + NT + 1;
  wire [FD-1:0] dd; wire ddv_, ddr; wire [FR-1:0] dq; wire dqv, dqr; wire dbusy, dtv; wire [7:0] dtc; wire [8:0] ackb; wire [53:0] sinkw;
  wire [2:0] dreq; wire [95:0] daddr;
  xcry_dma #(.NT(NT), .ME(TILE), .REV(REV)) dma (.clk(clk), .rst(c_rst), .ord_valid(o_valid && o_unit == 2), .ord_ready(o_ready[2]),
    .ord_op(o_op), .ord_src(o_td[127:0]), .ord_dst(o_td[255:128]), .ord_tab(o_td[383:256]), .ord_mc(o_mc), .ord_pos(o_td[511:384]), .ord_cs(o_td[639:512]),
    .ord_w(o_w), .ord_s(o_s), .sw_want(dw), .sw_sem(ds), .sw_grant(dg), .done_v(ddv), .done_s(dds), .trap_v(dtv),
    .trap_code(dtc), .d_out(dd), .d_out_v(ddv_), .d_out_r(ddr), .q_out(dq), .q_out_v(dqv), .q_out_r(dqr),
    .ack_bytes(ackb), .sink_w(sinkw), .m_req(dreq), .m_addr(daddr), .m_gnt(gnt[8:6]), .m_rvalid(rv[8:6]), .m_rdata(rdata[6*LW +: 3*LW]),
    .busy(dbusy), .bytes_moved(dmab));
  assign req[8:6] = dreq; assign we[8:6] = 3'b0; assign addr[6*32 +: 96] = daddr; assign wdata[6*LW +: 3*LW] = 0;
  assign wbe[6*64 +: 192] = 0;
  wire [6:0] nreq, nwe; wire [223:0] naddr; wire [3583:0] nwdata; wire [447:0] nwbe;
  xcry_nif #(.NT(NT)) nif (.clk(clk), .rst(rst), .d_out(d_out), .d_out_v(d_out_v), .d_out_r(d_out_r), .d_in(d_in),
    .d_in_v(d_in_v), .d_in_r(d_in_r), .q_out(q_out), .q_out_v(q_out_v), .q_out_r(q_out_r), .q_in(q_in), .q_in_v(q_in_v),
    .q_in_r(q_in_r), .k_out(k_out), .k_out_v(k_out_v), .k_out_r(k_out_r), .k_in(k_in), .k_in_v(k_in_v), .k_in_r(k_in_r),
    .dma_d(dd), .dma_d_v(ddv_), .dma_d_r(ddr), .dma_q(dq), .dma_q_v(dqv), .dma_q_r(dqr), .ack_bytes(ackb), .sink_w(sinkw),
    .sem_v(nsv), .sem_s(nss), .m_req(nreq), .m_we(nwe), .m_addr(naddr), .m_wdata(nwdata), .m_wbe(nwbe),
    .m_gnt(gnt[15:9]), .m_rvalid(rv[15:9]), .m_rdata(rdata[9*LW +: 7*LW]));
  assign req[15:9] = nreq; assign we[15:9] = nwe; assign addr[9*32 +: 224] = naddr; assign wdata[9*LW +: 7*LW] = nwdata;
  assign wbe[9*64 +: 448] = nwbe;
  // ---------------- VPU
  generate if (VPU) begin : vpu
    wire [1:0] vr, vw; wire [63:0] va; wire [1023:0] vd; wire [127:0] vb; wire [6:0] vl;
    xcry_vpu u (.clk(clk), .rst(c_rst), .op_valid(v_valid), .op_f3(v_f3), .op_f7(v_f7), .op_rd(v_rd), .op_rs1(v_rs1),
      .op_rs2(v_rs2), .xs1(v_xs1), .xs2(v_xs2), .fs1(v_fs1), .td(v_td), .done(v_done), .wx(v_wx), .wf(v_wf),
      .res(v_res), .trap_v(vtrap_v), .trap_code(vtc), .m_req(vr), .m_we(vw), .m_addr(va), .m_wdata(vd), .m_wbe(vb),
      .m_gnt(gnt[17:16]), .m_rvalid(rv[17:16]), .m_rdata(rdata[16*LW +: 2*LW]), .vl(vl), .busy_cycles(vpub));
    assign req[17:16] = vr; assign we[17:16] = vw; assign addr[16*32 +: 64] = va; assign wdata[16*LW +: 2*LW] = vd;
    assign wbe[16*64 +: 128] = vb; assign v_trap = vtrap_v;
  end else begin : novpu
    reg dn; always @(posedge clk) dn <= v_valid;
    assign v_done = dn; assign v_wx = 0; assign v_wf = 0; assign v_res = 0; assign v_trap = dn; assign vpub = 0;
    assign vtrap_v = 0; assign vtc = 0;
    assign req[17:16] = 0; assign we[17:16] = 0; assign addr[16*32 +: 64] = 0; assign wdata[16*LW +: 2*LW] = 0;
    assign wbe[16*64 +: 128] = 0;
  end endgenerate
  // ---------------- STU
  wire sbusy, stv; wire [7:0] stc;
  generate if (STU) begin : stu
    wire [1:0] sr, swe; wire [63:0] sa; wire [1023:0] sd; wire [127:0] sb;
    xcry_stu u (.clk(clk), .rst(c_rst), .ord_valid(o_valid && o_unit == 3), .ord_ready(o_ready[3]), .ord_td(o_td),
      .ord_op(o_op), .ord_f(o_f), .ord_var(o_acc[0]),
      .ord_w(o_w), .ord_s(o_s), .sw_want(sw), .sw_sem(ss), .sw_grant(sg), .done_v(sdv), .done_s(sds), .trap_v(stv),
      .trap_code(stc), .m_req(sr), .m_we(swe), .m_addr(sa), .m_wdata(sd), .m_wbe(sb), .m_gnt(gnt[19:18]),
      .m_rvalid(rv[19:18]), .m_rdata(rdata[18*LW +: 2*LW]), .busy(sbusy), .busy_cycles(stub));
    assign req[19:18] = sr; assign we[19:18] = swe; assign addr[18*32 +: 64] = sa; assign wdata[18*LW +: 2*LW] = sd;
    assign wbe[18*64 +: 128] = sb;
  end else begin : nostu
    assign o_ready[3] = 1'b0; assign sw = 0; assign ss = 0; assign sdv = 0; assign sds = 0; assign stv = 0; assign stc = 0;
    assign sbusy = 0; assign stub = 0;
    assign req[19:18] = 0; assign we[19:18] = 0; assign addr[18*32 +: 64] = 0; assign wdata[18*LW +: 2*LW] = 0;
    assign wbe[18*64 +: 128] = 0;
  end endgenerate
  assign o_ready[1:0] = mx_ready;
  assign units_idle = !mxbusy[0] && !mxbusy[1] && !dbusy && !sbusy;
  assign busy = !halted || !units_idle;
  assign trap_v = c_trap | mx_trap[0] | mx_trap[1] | dtv | stv;
  assign trap_code = c_trap ? c_tc : mx_trap[0] ? mx_tc[7:0] : mx_trap[1] ? mx_tc[15:8] : dtv ? dtc : stc;
`ifndef SYNTHESIS
  always @(posedge clk) if (!rst && trap_v) $display("TRAPCODE %0d %h", TILE, trap_code);   // cosim (task 85)
`endif
endmodule
