// Testbench for xcry_sram (task 20d): each port plays a list of line requests (one per cycle while granted).
// ops.hex: per port, LEN entries {we, addr[30:0]}; wdata of a write = 16 copies of {port, index}.
`timescale 1ns/1ps
module tb_sram;
  parameter P = 4, NB = 32, DEPTH = 64, LEN = 64;
  localparam LW = 512;
  reg clk = 0, rst = 1;
  always #1 clk = ~clk;
  reg [P-1:0] req, we; reg [P*32-1:0] addr; reg [P*LW-1:0] wdata;
  wire [P-1:0] gnt, rvalid; wire [P*LW-1:0] rdata; wire [63:0] hpm7;
  xcry_sram #(.P(P), .NB(NB), .DEPTH(DEPTH)) u (.clk(clk), .rst(rst), .req(req), .we(we), .addr(addr), .wdata(wdata),
    .wbe({P*LW/8{1'b1}}),
    .gnt(gnt), .rvalid(rvalid), .rdata(rdata), .hpm7(hpm7));
  reg [31:0] OPS [0:P*LEN-1]; reg [31:0] CNT [0:P-1];
  integer idx [0:P-1]; integer done_at [0:P-1]; integer p, cyc, f, left; reg [P-1:0] gs;
  task drive;
    for (p = 0; p < P; p = p + 1) begin
      req[p] = idx[p] < CNT[p];
      we[p] = OPS[p*LEN + idx[p]][31];
      addr[p*32 +: 32] = {1'b0, OPS[p*LEN + idx[p]][30:0]};
      wdata[p*LW +: LW] = {16{p[15:0], idx[p][15:0]}};
    end
  endtask
  initial begin
    $readmemh("ops.hex", OPS); $readmemh("cnt.hex", CNT);
    f = $fopen("rd.hex", "w");
    req = 0;
    for (p = 0; p < P; p = p + 1) begin idx[p] = 0; done_at[p] = 0; end
    @(negedge clk); @(negedge clk); rst = 0;
    cyc = 0;
    drive;
    left = 1;
    while (left) begin
      #0.5 gs = gnt;
      @(posedge clk); #0.1;
      for (p = 0; p < P; p = p + 1) if (rvalid[p]) $fwrite(f, "%0d %08x\n", p, rdata[p*LW +: 32]);
      @(negedge clk);
      cyc = cyc + 1;
      left = 0;
      for (p = 0; p < P; p = p + 1) begin
        if (gs[p]) begin idx[p] = idx[p] + 1; if (idx[p] == CNT[p]) done_at[p] = cyc; end
        if (idx[p] < CNT[p]) left = 1;
      end
      drive;
    end
    @(posedge clk); #0.1;
    for (p = 0; p < P; p = p + 1) if (rvalid[p]) $fwrite(f, "%0d %08x\n", p, rdata[p*LW +: 32]);
    $fclose(f);
    for (p = 0; p < P; p = p + 1) $display("DONE %0d %0d", p, done_at[p]);
    $display("HPM7 %0d", hpm7);
    $finish;
  end
endmodule
