// Xcry 0.3.6 RTL (task 20d): tile SRAM, NB banks of 64-byte lines (bank = line address mod NB, the 64-byte
// interleave of the ISA), P request ports (MX0, MX1, DMA, VPU / core), one line per port per cycle.
// Each bank grants one port per cycle, round robin from the port after the last winner; a port that requests
// and is not granted holds its request (stall). hpm7 counts stalled port-cycles (CSR xcry_hpm7).
// Reads return the line one cycle after the grant. The product would map banks onto SRAM macros from the
// foundry memory compiler (FPGA: URAM / BRAM). 20b/20e: wbe = byte write enables of each port (LW/8 bits).
module xcry_sram #(parameter P = 4, parameter NB = 32, parameter DEPTH = 64, parameter LW = 512) (
  input clk, input rst,
  input [P-1:0] req, input [P-1:0] we, input [P*32-1:0] addr, input [P*LW-1:0] wdata, input [P*LW/8-1:0] wbe,
  output reg [P-1:0] gnt, output reg [P-1:0] rvalid, output reg [P*LW-1:0] rdata,
  output reg [63:0] hpm7
);
  localparam BW = $clog2(NB), PW = (P > 1) ? $clog2(P) : 1;
  reg [PW-1:0] last [0:NB-1];                // last winner per bank
  reg [PW-1:0] win [0:NB-1]; reg wv [0:NB-1];
  integer b, k, p, c, sb, sp, rp;   // separate loop variables per always block
  always @* begin
    for (b = 0; b < NB; b = b + 1) begin
      wv[b] = 0; win[b] = 0;
      for (k = 1; k <= P; k = k + 1) begin
        p = (last[b] + k) % P;
        if (!wv[b] && req[p] && (addr[p*32 +: 32] % NB) == b) begin wv[b] = 1; win[b] = p; end
      end
    end
    for (p = 0; p < P; p = p + 1) gnt[p] = req[p] && wv[addr[p*32 +: 32] % NB] && win[addr[p*32 +: 32] % NB] == p;
  end
  wire [LW-1:0] bq [0:NB-1];
  genvar g;
  generate for (g = 0; g < NB; g = g + 1) begin : bank
    reg [LW-1:0] mem [0:DEPTH-1];
    reg [LW-1:0] q;
    wire [31:0] a = addr[win[g]*32 +: 32];
    integer y;
    always @(posedge clk) if (wv[g]) begin
      if (we[win[g]]) begin
        for (y = 0; y < LW / 8; y = y + 1)
          if (wbe[win[g]*(LW/8) + y]) mem[a / NB][y*8 +: 8] <= wdata[win[g]*LW + y*8 +: 8];
      end else q <= mem[a / NB]
`ifdef XCRY_SRAM_FAULT
        // P-018 tests only: stuck-at-1 cell (bank, line, bit) to check that MBIST finds and locates it
        | ((g == `XCRY_SRAM_FAULT_BANK && a / NB == `XCRY_SRAM_FAULT_LINE) ? ({{(LW-1){1'b0}}, 1'b1} << `XCRY_SRAM_FAULT_BIT) : {LW{1'b0}})
`endif
        ;
    end
    assign bq[g] = q;
  end endgenerate
  // read data: the bank of each granted read, one cycle later
  reg [BW-1:0] rb [0:P-1];
  always @(posedge clk) begin
    if (rst) begin
      hpm7 <= 0; rvalid <= 0;
      for (sb = 0; sb < NB; sb = sb + 1) last[sb] <= P - 1;
    end else begin
      for (sb = 0; sb < NB; sb = sb + 1) if (wv[sb]) last[sb] <= win[sb];
      c = 0;
      for (sp = 0; sp < P; sp = sp + 1) begin
        if (req[sp] && !gnt[sp]) c = c + 1;
        rvalid[sp] <= gnt[sp] && !we[sp];
        rb[sp] <= addr[sp*32 +: 32] % NB;
      end
      hpm7 <= hpm7 + c;
    end
  end
  always @* for (rp = 0; rp < P; rp = rp + 1) rdata[rp*LW +: LW] = bq[rb[rp]];
endmodule
