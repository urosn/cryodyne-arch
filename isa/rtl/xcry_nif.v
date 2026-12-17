// Xcry 0.3.7 RTL (tasks 20e / 20f): network interface of a tile on the three meshes of xcry_noc.
//
// Data mesh flit payload (WD = 1596 bits, LSB first): data[1535:0] (bytes 0..191), addr[39:0] (byte address at the
// destination: tile SRAM offset or LPDDR5X offset), nbytes[7:0] (1..192), s[4:0] + last (semaphore s += 1 at the
// destination when last), ackto[4:0] + ack (destination answers with an acknowledgement of nbytes to tile ackto).
// Request mesh payload (WR = 124): addr[39:0] (read at the target), nbytes[7:0], rmask[23:0] + redge (where the
// data goes), raddr[39:0], s[4:0] + last, ackto[4:0]. Acknowledgement mesh payload (WA = 8): nbytes.
// Sink: a data flit is written into tile SRAM through 4 write ports (a 192-byte flit spans at most 4 lines), then
// it signals the semaphore and sends the acknowledgement. Server: a read request is read through 3 read ports
// (requests never span more than 3 lines, see xcry_dma) and answered on the data mesh; the data mesh output is
// shared round robin with the DMA. Acknowledgements are counted for the DMA (ack_bytes).
module xcry_nif #(parameter NT = 24) (
  input clk, input rst,
  // meshes (local ports): data, request, acknowledgement
  output [1596+NT:0] d_out, output d_out_v, input d_out_r, input [1596+NT:0] d_in, input d_in_v, output d_in_r,
  output [124+NT:0] q_out, output q_out_v, input q_out_r, input [124+NT:0] q_in, input q_in_v, output q_in_r,
  output reg [8+NT:0] k_out, output reg k_out_v, input k_out_r, input [8+NT:0] k_in, input k_in_v, output k_in_r,
  // DMA side
  input [1596+NT:0] dma_d, input dma_d_v, output dma_d_r, input [124+NT:0] dma_q, input dma_q_v, output dma_q_r,
  output [8:0] ack_bytes, output reg sem_v, output reg [4:0] sem_s,
  // task 85: every data flit written into this tile's SRAM that asks for an acknowledgement:
  // {valid, ackto[4:0], addr[39:0], nbytes[7:0]} (the DMA counts the raw rows of DMA.ROPE2 groups with it)
  output [53:0] sink_w,
  // SRAM: ports 0..3 write (sink), 4..6 read (server)
  output reg [6:0] m_req, output reg [6:0] m_we, output reg [223:0] m_addr, output reg [3583:0] m_wdata,
  output reg [447:0] m_wbe, input [6:0] m_gnt, input [6:0] m_rvalid, input [3583:0] m_rdata
);
  localparam WD = 1596, WR = 124, FD = WD + NT + 1, FR = WR + NT + 1;
  // ---------------- request mesh: only the DMA injects; acknowledgements are counted
  assign q_out = dma_q; assign q_out_v = dma_q_v; assign dma_q_r = q_out_r;
  assign k_in_r = 1'b1;
  assign ack_bytes = k_in_v ? {1'b0, k_in[7:0]} : 9'd0;

  // ---------------- sink
  wire [39:0] s_a = d_in[1575:1536]; wire [7:0] s_n = d_in[1583:1576];
  wire [4:0] s_s = d_in[1588:1584]; wire s_last = d_in[1589]; wire [4:0] s_to = d_in[1594:1590]; wire s_ack = d_in[1595];
  wire [2:0] s_nl = (s_a[5:0] + s_n + 63) >> 6;
  wire [2559:0] s_ext = {1024'd0, d_in[1535:0]} << (s_a[5:0] * 8);
  wire [319:0] s_msk = ((320'd1 << s_n) - 1) << s_a[5:0];
  reg [3:0] s_done;                          // lines of the head flit already written
  wire ack_ok = !s_ack || !k_out_v || k_out_r;
  reg [3:0] s_g; integer i, ci, cj;
  always @* begin
    s_g = s_done;
    for (ci = 0; ci < 4; ci = ci + 1) if (m_gnt[ci]) s_g[ci] = 1'b1;
  end
  wire [3:0] s_need = (4'd1 << s_nl) - 4'd1;
  wire s_all = d_in_v && ((s_g & s_need) == s_need);
  assign d_in_r = s_all && ack_ok;
  assign sink_w = {d_in_r && s_ack, s_to, s_a, s_n};

  // ---------------- server
  reg sv_busy; reg [WR-1:0] sv_q; reg [2:0] sv_g, sv_d; reg [511:0] sv_l [0:2];
  wire [39:0] sv_a = sv_q[39:0]; wire [7:0] sv_n = sv_q[47:40];
  wire [2:0] sv_nl = (sv_a[5:0] + sv_n + 63) >> 6;
  wire [2:0] sv_need = (3'd1 << sv_nl) - 1;
  reg sf_v; reg [FD-1:0] sf;                 // response flit waiting for the data mesh
  assign q_in_r = !sv_busy;
  // ---------------- data mesh output: server response or DMA flit, round robin
  reg pri;
  wire take_sf = sf_v && (pri || !dma_d_v);
  assign d_out = take_sf ? sf : dma_d;
  assign d_out_v = sf_v || dma_d_v;
  assign dma_d_r = d_out_r && !take_sf;

  // ---------------- SRAM requests
  always @* begin
    m_req = 7'd0; m_we = 7'd0; m_addr = 224'd0; m_wdata = 3584'd0; m_wbe = 448'd0;
    if (d_in_v)
      for (cj = 0; cj < 4; cj = cj + 1)
        if (cj < s_nl && !s_done[cj]) begin
          m_req[cj] = 1'b1; m_we[cj] = 1'b1; m_addr[cj*32 +: 32] = (s_a[31:0] >> 6) + cj;
          m_wdata[cj*512 +: 512] = s_ext[cj*512 +: 512]; m_wbe[cj*64 +: 64] = s_msk[cj*64 +: 64];
        end
    if (sv_busy)
      for (cj = 0; cj < 3; cj = cj + 1)
        if (sv_need[cj] && !sv_g[cj]) begin m_req[4+cj] = 1'b1; m_addr[(4+cj)*32 +: 32] = (sv_a[31:0] >> 6) + cj; end
  end

  reg [1535:0] rd; reg [1535:0] cat;
  always @(posedge clk) begin
    sem_v <= 1'b0;
    if (rst) begin s_done <= 0; sv_busy <= 0; sf_v <= 0; k_out_v <= 0; pri <= 0; end
    else begin
      // sink
      if (d_in_r) begin
        s_done <= 4'd0;
        if (s_last && s_s != 0) begin sem_v <= 1'b1; sem_s <= s_s; end
      end else if (d_in_v) s_done <= s_g;
      if (d_in_r && s_ack) begin k_out_v <= 1'b1; k_out <= {1'b0, {NT{1'b0}} | ({{(NT-1){1'b0}}, 1'b1} << s_to), s_n}; end
      else if (k_out_r) k_out_v <= 1'b0;
`ifdef DBG
      if (d_in_v) $display("%0t NIF d_in_v s_g=%b s_nl=%0d gnt=%b ack_ok=%0d", $time, s_g, s_nl, m_gnt, ack_ok);
      if (d_in_r) $display("%0t NIF sink a=%h n=%0d ackto%0d", $time, s_a, s_n, s_to);
      if (!sv_busy && q_in_v) $display("%0t NIF serve a=%h", $time, q_in[39:0]);
`endif
      // server
      if (!sv_busy && q_in_v) begin sv_busy <= 1'b1; sv_q <= q_in[WR-1:0]; sv_g <= 0; sv_d <= 0; end
      if (sv_busy) begin
        sv_g <= sv_g | m_gnt[6:4];
        for (i = 0; i < 3; i = i + 1) if (m_rvalid[4+i]) sv_l[i] <= m_rdata[(4+i)*512 +: 512];
        sv_d <= sv_d | m_rvalid[6:4];
        if ((sv_d | m_rvalid[6:4]) == sv_need && (!sf_v || (d_out_r && take_sf))) begin
          cat = {m_rvalid[6] ? m_rdata[3583:3072] : sv_l[2], m_rvalid[5] ? m_rdata[3071:2560] : sv_l[1],
                 m_rvalid[4] ? m_rdata[2559:2048] : sv_l[0]};
          rd = cat >> (sv_a[5:0] * 8);
          for (i = 0; i < 192; i = i + 1) if (i >= sv_n) rd[i*8 +: 8] = 8'd0;
          // data flit: dest = rmask / redge, addr = raddr, s / last, ack to ackto
          sf <= {sv_q[72], sv_q[71:48], 1'b1, sv_q[123:119], sv_q[118], sv_q[117:113], sv_n, sv_q[112:73], rd};
          sf_v <= 1'b1; sv_busy <= 1'b0;
        end else if (d_out_r && take_sf) sf_v <= 1'b0;
      end else if (d_out_r && take_sf) sf_v <= 1'b0;
      if (d_out_v && d_out_r) pri <= !take_sf;
    end
  end
endmodule
