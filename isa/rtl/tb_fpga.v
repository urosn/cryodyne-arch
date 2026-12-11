// Testbench for xcry_fpga_top (task 20l): the 4-tile FPGA build with its AXI4 memory ports on one behavioural
// AXI memory (dram.hex / dram_out.hex, byte per line) and the host loading programs and data through AXI4-Lite.
// Same inputs as tb_chip (prog.hex, init.hex, dump.hex, +RUN); tiles 0, 1, 6, 7.
`timescale 1ns/1ps
module tb_fpga;
  parameter NMAX = 16384, DSIZE = 524288, DEPTH = 256, LAT = 24; parameter [63:0] MXM = 64'h003;
  reg clk = 0, rst_n = 0;
  always #1 clk = ~clk;
  reg [11:0] awaddr; reg awvalid = 0; wire awready; reg [31:0] wdata; reg wvalid = 0; wire wready;
  wire [1:0] bresp; wire bvalid; reg bready = 1; reg [11:0] araddr; reg arvalid = 0; wire arready;
  wire [31:0] rdata; wire [1:0] rresp; wire rvalid; reg rready = 1;
  wire [8*64-1:0] m_awaddr, m_araddr; wire [63:0] m_awlen, m_arlen; wire [23:0] m_awsize, m_arsize;
  wire [15:0] m_awburst, m_arburst; wire [7:0] m_awvalid, m_wlast, m_wvalid, m_bready, m_arvalid, m_rready;
  wire [8*512-1:0] m_wdata; wire [8*64-1:0] m_wstrb;
  reg [7:0] m_awready, m_wready, m_bvalid, m_arready, m_rlast, m_rvalid; reg [8*512-1:0] m_rdata;
  xcry_fpga_top #(.DEPTH(DEPTH), .MXM(MXM)) dut (.clk(clk), .rst_n(rst_n), .s_awaddr(awaddr), .s_awvalid(awvalid),
    .s_awready(awready), .s_wdata(wdata), .s_wvalid(wvalid), .s_wready(wready), .s_bresp(bresp), .s_bvalid(bvalid),
    .s_bready(bready), .s_araddr(araddr), .s_arvalid(arvalid), .s_arready(arready), .s_rdata(rdata), .s_rresp(rresp),
    .s_rvalid(rvalid), .s_rready(rready), .m_awaddr(m_awaddr), .m_awlen(m_awlen), .m_awsize(m_awsize),
    .m_awburst(m_awburst), .m_awvalid(m_awvalid), .m_awready(m_awready), .m_wdata(m_wdata), .m_wstrb(m_wstrb),
    .m_wlast(m_wlast), .m_wvalid(m_wvalid), .m_wready(m_wready), .m_bresp(16'd0), .m_bvalid(m_bvalid),
    .m_bready(m_bready), .m_araddr(m_araddr), .m_arlen(m_arlen), .m_arsize(m_arsize), .m_arburst(m_arburst),
    .m_arvalid(m_arvalid), .m_arready(m_arready), .m_rdata(m_rdata), .m_rresp(16'd0), .m_rlast(m_rlast),
    .m_rvalid(m_rvalid), .m_rready(m_rready));
  // ---------------- behavioural AXI memory, 8 ports. Task 72: each port takes up to 16 writes and 16 reads in
  // flight and answers them in order after LAT cycles (HBM-like latency), so the bridge's outstanding window counts.
  reg [7:0] MEM [0:DSIZE-1];
  reg [63:0] awq [0:127], arq [0:127]; reg [7:0] arl [0:127]; reg [31:0] art [0:127], bt [0:127];
  reg [7:0] awh [0:7], awt [0:7], arh [0:7], art_ [0:7], bh [0:7], btl [0:7], wbt [0:7], rbt [0:7];
  reg [31:0] cyc; integer p, y;
  always @(posedge clk) begin
    cyc <= rst_n ? cyc + 1 : 0;
    for (p = 0; p < 8; p = p + 1) begin
      if (!rst_n) begin
        awh[p] = 0; awt[p] = 0; arh[p] = 0; art_[p] = 0; bh[p] = 0; btl[p] = 0; wbt[p] = 0; rbt[p] = 0;
        m_awready[p] <= 0; m_wready[p] <= 0; m_bvalid[p] <= 0; m_arready[p] <= 0; m_rvalid[p] <= 0; m_rlast[p] <= 0;
      end else begin
        // AW: queue the burst address
        if (m_awvalid[p] && m_awready[p]) begin awq[p*16 + awt[p] % 16] = m_awaddr[p*64 +: 64]; awt[p] = awt[p] + 1; end
        m_awready[p] <= !(m_awvalid[p] && m_awready[p]) && awt[p] - awh[p] < 15;
        // W: beats of the oldest queued burst; on the last one its B response is due LAT cycles later
        if (m_wvalid[p] && m_wready[p]) begin
          for (y = 0; y < 64; y = y + 1)
            if (m_wstrb[p*64 + y]) MEM[awq[p*16 + awh[p] % 16] + wbt[p] * 64 + y] = m_wdata[p*512 + y*8 +: 8];
          wbt[p] = wbt[p] + 1;
          if (m_wlast[p]) begin bt[p*16 + btl[p] % 16] = cyc + LAT; btl[p] = btl[p] + 1; awh[p] = awh[p] + 1; wbt[p] = 0; end
        end
        m_wready[p] <= 1'b1;
        // B in order
        if (m_bvalid[p] && m_bready[p]) bh[p] = bh[p] + 1;
        m_bvalid[p] <= bh[p] != btl[p] && bt[p*16 + bh[p] % 16] <= cyc;
        // AR: queue address, length and due time
        if (m_arvalid[p] && m_arready[p]) begin
          arq[p*16 + art_[p] % 16] = m_araddr[p*64 +: 64]; arl[p*16 + art_[p] % 16] = m_arlen[p*8 +: 8];
          art[p*16 + art_[p] % 16] = cyc + LAT; art_[p] = art_[p] + 1;
        end
        m_arready[p] <= !(m_arvalid[p] && m_arready[p]) && art_[p] - arh[p] < 15;
        // R: beats of the oldest due read, in order
        if (m_rvalid[p] && m_rready[p]) begin
          if (m_rlast[p]) begin arh[p] = arh[p] + 1; rbt[p] = 0; end else rbt[p] = rbt[p] + 1;
        end
        if (arh[p] != art_[p] && art[p*16 + arh[p] % 16] <= cyc) begin
          m_rvalid[p] <= 1'b1; m_rlast[p] <= rbt[p] == arl[p*16 + arh[p] % 16];
          for (y = 0; y < 64; y = y + 1) m_rdata[p*512 + y*8 +: 8] <= MEM[arq[p*16 + arh[p] % 16] + rbt[p] * 64 + y];
        end else m_rvalid[p] <= 1'b0;
      end
    end
  end
  // ---------------- host (AXI4-Lite)
  task lw_(input [11:0] a, input [31:0] d);
    begin
      @(negedge clk); awaddr = a; awvalid = 1; wdata = d; wvalid = 1;
      while (!(awready)) @(negedge clk); awvalid = 0;
      while (!(wready) && wvalid) @(negedge clk); wvalid = 0;
      while (!bvalid) @(negedge clk);
      @(negedge clk);
    end
  endtask
  task lr_(input [11:0] a, output [31:0] d);
    begin
      @(negedge clk); araddr = a; arvalid = 1;
      while (!arready) @(negedge clk); arvalid = 0;
      while (!rvalid) @(negedge clk); d = rdata; @(negedge clk);
    end
  endtask
  task waitidle; reg [31:0] s; begin s = 1; while (s) lr_(12'h080, s); end endtask
  reg [63:0] PROG [0:NMAX-1]; reg [543:0] INIT [0:NMAX-1]; reg [31:0] DUMP [0:NMAX-1];
  integer nprog, ninit, ndump, i, f, k, maxc; reg [23:0] runm; reg [31:0] h, b, t, c0, c1, tr;
  initial begin
    if (!$value$plusargs("NPROG=%d", nprog)) nprog = 0;
    if (!$value$plusargs("NINIT=%d", ninit)) ninit = 0;
    if (!$value$plusargs("NDUMP=%d", ndump)) ndump = 0;
    if (!$value$plusargs("RUN=%h", runm)) runm = 1;
    if (!$value$plusargs("MAXC=%d", maxc)) maxc = 200000;
    for (i = 0; i < DSIZE; i = i + 1) MEM[i] = 0;
    $readmemh("dram.hex", MEM);
    $readmemh("prog.hex", PROG); $readmemh("init.hex", INIT); $readmemh("dump.hex", DUMP);
    repeat (4) @(negedge clk); rst_n = 1; repeat (3) @(negedge clk);
    for (i = 0; i < nprog; i = i + 1) begin
      lw_(12'h004, PROG[i][63:56]); lw_(12'h008, PROG[i][55:32]); lw_(12'h040, PROG[i][31:0]);
      lw_(12'h000, 32'h80000004); waitidle;
    end
    for (i = 0; i < ninit; i = i + 1) begin
      lw_(12'h004, INIT[i][543:536]); lw_(12'h008, INIT[i][535:512]);
      for (k = 0; k < 16; k = k + 1) lw_(12'h040 + 4 * k, INIT[i][k*32 +: 32]);
      lw_(12'h000, 32'h80000005); waitidle;
    end
    lr_(12'h090, c0);
    lw_(12'h040, runm); lw_(12'h000, 32'h80000006); waitidle;
    h = 0; b = 1; tr = 0;
    while (((h & runm) != runm || (b & runm) != 0) && tr == 0) begin
      lr_(12'h084, h); lr_(12'h088, b); lr_(12'h08C, tr); lr_(12'h090, c1);
      if (c1 - c0 > maxc) begin h = runm; b = 0; end
    end
    $display("CYCLES %0d", c1 - c0);
    if (tr & runm) $display("TRAPPED %h", tr);
    lw_(12'h040, 0); lw_(12'h000, 32'h80000006); waitidle;
    f = $fopen("out.hex", "w");
    for (i = 0; i < ndump; i = i + 1) begin
      lw_(12'h004, DUMP[i][31:24]); lw_(12'h008, DUMP[i][23:0]); lw_(12'h000, 32'h80000001); waitidle;
      for (k = 15; k >= 0; k = k - 1) begin lr_(12'h040 + 4 * k, t); $fwrite(f, "%08x", t); end
      $fwrite(f, "\n");
    end
    $fclose(f);
    $writememh("dram_out.hex", MEM);
    $finish;
  end
endmodule
