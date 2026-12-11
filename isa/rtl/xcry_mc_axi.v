// Xcry 0.3.7 RTL (task 20l): one LPDDR5X controller port of the chip as an AXI4 master, for the FPGA build
// (V80: DDR4 / HBM behind the Versal NoC) and for any memory controller IP with an AXI port.
// Write flits (data mesh, from the tiles) become one AXI write burst of up to 4 beats of 64 bytes with byte
// strobes, then the acknowledgement to the sender; read requests become one AXI read burst, answered with a data
// flit to the requester (same fields as xcry_mc_stub). AXI address = BASE + DRAM offset.
// Task 72: up to OW writes and OR reads in flight (one AXI ID, so responses return in order): write flits and
// read requests wait in FIFOs; AW, W, B, AR and R run independently. HBM needs many transactions in flight.
module xcry_mc_axi #(parameter NT = 24, parameter [63:0] BASE = 64'h0, parameter OW = 8, parameter OR = 8) (
  input clk, input rst,
  input [1596+NT:0] d_in, input d_in_v, output reg d_in_r,
  output reg [1596+NT:0] d_out, output reg d_out_v, input d_out_r,
  input [124+NT:0] q_in, input q_in_v, output reg q_in_r,
  output reg [8+NT:0] k_out, output reg k_out_v, input k_out_r,
  // AXI4 master
  output reg [63:0] awaddr, output reg [7:0] awlen, output [2:0] awsize, output [1:0] awburst, output reg awvalid, input awready,
  output reg [511:0] wdata, output reg [63:0] wstrb, output reg wlast, output reg wvalid, input wready,
  input [1:0] bresp, input bvalid, output reg bready,
  output reg [63:0] araddr, output reg [7:0] arlen, output [2:0] arsize, output [1:0] arburst, output reg arvalid, input arready,
  input [511:0] rdata, input [1:0] rresp, input rlast, input rvalid, output reg rready
);
  localparam WD = 1596, FD = WD + NT + 1, QW = 125 + NT;
  assign awsize = 3'd6; assign awburst = 2'b01; assign arsize = 3'd6; assign arburst = 2'b01;
  // ---------------- write FIFO: entries enter on d_in, leave at their B response
  reg [FD-1:0] wf [0:OW-1]; reg [7:0] w_in, w_aw, w_w, w_b;      // free-running pointers
  wire [7:0] w_cnt = w_in - w_b;
  function [2:0] nl(input [39:0] a, input [7:0] n); nl = (a[5:0] + n + 63) >> 6; endfunction
  wire [FD-1:0] fa = wf[w_aw % OW], fw = wf[w_w % OW], fb = wf[w_b % OW];
  wire [39:0] wa_aw = fa[1575:1536], wa_w = fw[1575:1536];
  wire [7:0] wn_aw = fa[1583:1576], wn_w = fw[1583:1576], wn_b = fb[1583:1576];
  wire [2047:0] wext = {512'd0, fw[1535:0]} << (wa_w[5:0] * 8);
  wire [255:0] wmsk = ((256'd1 << wn_w) - 256'd1) << wa_w[5:0];
  reg [1:0] beat;
  // ---------------- read FIFO: entries enter on q_in, leave when their data flit is sent
  reg [QW-1:0] rf [0:OR-1]; reg [7:0] r_in, r_ar, r_r;
  wire [7:0] r_cnt = r_in - r_r;
  wire [QW-1:0] qa = rf[r_ar % OR], qr = rf[r_r % OR];
  wire [39:0] ra_ar = qa[39:0], ra_r = qr[39:0]; wire [7:0] rn_ar = qa[47:40], rn_r = qr[47:40];
  reg [1:0] rbeat; reg [2047:0] buf_; reg rdone;
  reg [1535:0] rd; integer i;
  always @(posedge clk) begin
    d_in_r <= 1'b0; q_in_r <= 1'b0;
    if (rst) begin
      w_in <= 0; w_aw <= 0; w_w <= 0; w_b <= 0; r_in <= 0; r_ar <= 0; r_r <= 0; beat <= 0; rbeat <= 0; rdone <= 0;
      awvalid <= 0; wvalid <= 0; bready <= 0; arvalid <= 0; rready <= 0; d_out_v <= 0; k_out_v <= 0;
    end else begin
      if (d_out_v && d_out_r) d_out_v <= 1'b0;
      if (k_out_v && k_out_r) k_out_v <= 1'b0;
      // accept
      if (d_in_v && !d_in_r && w_cnt < OW) begin wf[w_in % OW] <= d_in; w_in <= w_in + 1; d_in_r <= 1'b1; end
      if (q_in_v && !q_in_r && r_cnt < OR) begin rf[r_in % OR] <= q_in; r_in <= r_in + 1; q_in_r <= 1'b1; end
      // AW
      if (awvalid && awready) begin awvalid <= 1'b0; w_aw <= w_aw + 1; end
      else if (!awvalid && w_aw != w_in) begin
        awaddr <= BASE + {wa_aw[39:6], 6'd0}; awlen <= nl(wa_aw, wn_aw) - 1; awvalid <= 1'b1;
      end
      // W (bursts in AW order, after their AW)
      if (wvalid && wready) begin
        if (wlast) begin wvalid <= 1'b0; beat <= 0; w_w <= w_w + 1; end
        else beat <= beat + 1;
      end
      if ((!wvalid || (wready && !wlast)) && w_w != w_aw) begin
        begin : wbeat
          reg [1:0] b; b = (wvalid && wready) ? beat + 1 : beat;
          wvalid <= 1'b1; wdata <= wext[b*512 +: 512]; wstrb <= wmsk[b*64 +: 64]; wlast <= b == nl(wa_w, wn_w) - 1;
        end
      end
      // B (in order): acknowledgement to the sender
      bready <= w_b != w_w && !k_out_v && !(bvalid && bready);
      if (bvalid && bready) begin
        w_b <= w_b + 1;
        if (fb[1595]) begin k_out_v <= 1'b1; k_out <= {1'b0, {{(NT-1){1'b0}}, 1'b1} << fb[1594:1590], wn_b}; end
      end
      // AR
      if (arvalid && arready) begin arvalid <= 1'b0; r_ar <= r_ar + 1; end
      else if (!arvalid && r_ar != r_in) begin
        araddr <= BASE + {ra_ar[39:6], 6'd0}; arlen <= nl(ra_ar, rn_ar) - 1; arvalid <= 1'b1;
      end
      // R (in order) -> data flit
      rready <= r_r != r_ar && !rdone;
      if (rvalid && rready) begin
        buf_[rbeat*512 +: 512] <= rdata; rbeat <= rbeat + 1;
        if (rlast) begin rdone <= 1'b1; rready <= 1'b0; end
      end
      if (rdone && !d_out_v) begin
        rd = buf_ >> (ra_r[5:0] * 8);
        for (i = 0; i < 192; i = i + 1) if (i >= rn_r) rd[i*8 +: 8] = 8'd0;
        d_out <= {qr[72], qr[71:48], 1'b1, qr[123:119], qr[118], qr[117:113], rn_r, qr[112:73], rd};
        d_out_v <= 1'b1; rdone <= 1'b0; rbeat <= 0; r_r <= r_r + 1;
      end
    end
  end
endmodule

// AXI4-Lite slave for the host (PCIe BAR through QDMA, or the CVA6 controller) driving the chip's host bus.
// Registers (32-bit): 0x00 CMD {sel[1:0], we[2], go[31]} (write go = 1 starts the access), 0x04 TILE, 0x08 ADDR,
// 0x40..0x7C DATA[16] (512-bit line / word in DATA[0]), 0x80 STATUS {busy}, 0x84 HALTED, 0x88 BUSYMASK,
// 0x8C TRAP, 0x90 / 0x94 CYCLES lo / hi. A read access fills DATA with the line.
module xcry_host_axil #(parameter NT = 24) (
  input clk, input rst,
  input [11:0] s_awaddr, input s_awvalid, output reg s_awready, input [31:0] s_wdata, input s_wvalid, output reg s_wready,
  output reg [1:0] s_bresp, output reg s_bvalid, input s_bready,
  input [11:0] s_araddr, input s_arvalid, output reg s_arready, output reg [31:0] s_rdata, output reg [1:0] s_rresp,
  output reg s_rvalid, input s_rready,
  output reg h_valid, output reg h_we, output reg [1:0] h_sel, output reg [4:0] h_tile, output reg [31:0] h_addr,
  output reg [511:0] h_wdata, input h_ready, input h_rvalid, input [511:0] h_rdata,
  input [NT-1:0] halted, input [NT-1:0] busy, input [NT-1:0] trap, input [63:0] cycles
);
  reg [31:0] cmd; reg [511:0] data; reg pend, rdw;
  reg [11:0] aw; reg awv, wv; reg [31:0] wd;
  always @(posedge clk) begin
    s_awready <= 1'b0; s_wready <= 1'b0; s_arready <= 1'b0;
    if (rst) begin s_bvalid <= 0; s_rvalid <= 0; h_valid <= 0; pend <= 0; rdw <= 0; awv <= 0; wv <= 0; end
    else begin
      // writes
      if (s_awvalid && !awv && !s_awready) begin aw <= s_awaddr; awv <= 1'b1; s_awready <= 1'b1; end
      if (s_wvalid && !wv && !s_wready) begin wd <= s_wdata; wv <= 1'b1; s_wready <= 1'b1; end
      if (awv && wv && !s_bvalid) begin
        awv <= 1'b0; wv <= 1'b0; s_bvalid <= 1'b1; s_bresp <= 2'b00;
        case (aw[7:0])
          8'h00: begin cmd <= wd; if (wd[31] && !pend) begin
            pend <= 1'b1; h_valid <= 1'b1; h_sel <= wd[1:0]; h_we <= wd[2]; h_wdata <= data; rdw <= !wd[2] && wd[1:0] == 2'd1;
          end end
          8'h04: h_tile <= wd[4:0];
          8'h08: h_addr <= wd;
          default: if (aw[7:6] == 2'b01) data[aw[5:2]*32 +: 32] <= wd;
        endcase
      end
      if (s_bvalid && s_bready) s_bvalid <= 1'b0;
      // host bus access
      if (h_valid && h_ready) begin h_valid <= 1'b0; if (!rdw) pend <= 1'b0; end
      if (rdw && h_rvalid) begin data <= h_rdata; rdw <= 1'b0; pend <= 1'b0; end
      // reads
      if (s_arvalid && !s_rvalid && !s_arready) begin
        s_arready <= 1'b1; s_rvalid <= 1'b1; s_rresp <= 2'b00;
        case (s_araddr[7:0])
          8'h00: s_rdata <= cmd; 8'h04: s_rdata <= h_tile; 8'h08: s_rdata <= h_addr;
          8'h80: s_rdata <= {31'd0, pend}; 8'h84: s_rdata <= halted; 8'h88: s_rdata <= busy; 8'h8C: s_rdata <= trap;
          8'h90: s_rdata <= cycles[31:0]; 8'h94: s_rdata <= cycles[63:32];
          default: s_rdata <= (s_araddr[7:6] == 2'b01) ? data[s_araddr[5:2]*32 +: 32] : 32'd0;
        endcase
      end
      if (s_rvalid && s_rready) s_rvalid <= 1'b0;
    end
  end
endmodule
