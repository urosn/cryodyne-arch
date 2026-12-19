// Xcry clocking (P-019): asynchronous FIFO, the one block through which every multi-bit stream crosses between
// clock domains (bought-IP boundaries: PCIe controller, LPDDR5X controllers, K1-link MAC; see step2/P019_TAKTOVI.md).
// Single bits and quasi-static words use xcry_sync2 (xcry_dft.v); nothing else may cross (lint_cdc.py).
//
// Classic design (Cummings, SNUG 2002): binary + Gray pointers of AW + 1 bits in each domain, the other side's Gray
// pointer brought over through xcry_sync2 (two flip-flops). Only one bit of a Gray pointer changes per step, so a
// sample taken while it changes is either the old or the new value, both safe: full and empty are pessimistic
// (they may stay asserted a few cycles longer), never optimistic.
//
// Interface: valid / ready on both sides; r_data is valid while r_valid (read from the storage array at the read
// pointer, no extra cycle). Depth 2^AW. Resets are synchronous to their own clock (rule of the design, lint_cdc.py);
// wrst and rrst must both be asserted, each for at least 3 cycles of its clock, before either side is used.
//
// Formal (FORMAL defined; formal/afifo.ys, results in step2/P019_TAKTOVI.md): no overflow, no underflow, Gray
// pointers consistent, and every word read is the word written at that position (symbolic position f_ptr).
module xcry_afifo #(parameter W = 64, parameter AW = 2) (
  input wclk, input wrst, input w_valid, input [W-1:0] w_data, output w_ready,
  input rclk, input rrst, output r_valid, output [W-1:0] r_data, input r_ready
);
  localparam D = 1 << AW;
  reg [W-1:0] mem [0:D-1];
  reg [AW:0] wbin, wgray, rbin, rgray;
  wire [AW:0] rq2, wq2;                                  // other side's Gray pointer, synchronised
  xcry_sync2 #(.W(AW + 1)) s_r2w (.clk(wclk), .rst(wrst), .d(rgray), .q(rq2));
  xcry_sync2 #(.W(AW + 1)) s_w2r (.clk(rclk), .rst(rrst), .d(wgray), .q(wq2));
  function [AW:0] g2b(input [AW:0] g);
    integer i;
    begin
      g2b[AW] = g[AW];
      for (i = AW - 1; i >= 0; i = i - 1) g2b[i] = g2b[i + 1] ^ g[i];
    end
  endfunction
  // full: the write pointer is D ahead of the (synchronised) read pointer: top two Gray bits differ, rest equal
  wire full = (wgray ^ rq2) == {2'b11, {(AW - 1){1'b0}}};
  wire empty = (rgray == wq2);
`ifdef XCRY_AFIFO_BUG_NOFULL
  assign w_ready = !wrst;                                // tests only: full ignored, the proof must fail (A3, A4)
`else
  assign w_ready = !full && !wrst;
`endif
  assign r_valid = !empty && !rrst;
  assign r_data = mem[rbin[AW-1:0]];
  wire wr = w_valid && w_ready, rd = r_valid && r_ready;
  wire [AW:0] wbin_n = wbin + 1'b1, rbin_n = rbin + 1'b1;
  always @(posedge wclk) begin
    if (wrst) begin wbin <= 0; wgray <= 0; end
    else if (wr) begin
      mem[wbin[AW-1:0]] <= w_data;
      wbin <= wbin_n; wgray <= wbin_n ^ (wbin_n >> 1);
    end
  end
  always @(posedge rclk) begin
    if (rrst) begin rbin <= 0; rgray <= 0; end
    else if (rd) begin rbin <= rbin_n; rgray <= rbin_n ^ (rbin_n >> 1); end
  end
`ifdef FORMAL
  // ---- proof obligations (global view: both domains visible). Start state: both sides reset.
  initial begin wbin = 0; wgray = 0; rbin = 0; rgray = 0; end
  (* anyconst *) reg [AW:0] f_ptr;                       // symbolic position for the data check
  wire [AW:0] fill = wbin - rbin;                        // true number of words
  wire [AW:0] rq2b = g2b(rq2), wq2b = g2b(wq2);
  // differences in pointer width (modulo 2^(AW+1)); a bare a - b against D would be 32 bits wide
  wire [AW:0] w_lead = wbin - rq2b, r_lead = rbin - rq2b, w2_lead = wq2b - rbin, f_off = f_ptr - rbin;
  always @(*) assert (wgray == (wbin ^ (wbin >> 1)));                   // A1 Gray pointers consistent
  always @(*) assert (rgray == (rbin ^ (rbin >> 1)));                   // A2
  always @(*) assert (fill <= D);                                       // A3 never more than D words
  always @(*) if (!full) assert (fill < D);                             // A4 an accepted write never overflows
  always @(*) if (!empty) assert (fill != 0);                           // A5 an accepted read never underflows
  // the synchronised pointers are old values: they lag, never lead (strengthening for induction)
  always @(*) assert (w_lead <= D);                                     // A6
  always @(*) assert (r_lead <= w_lead);                                 // A7
  always @(*) assert (w2_lead <= fill);                                  // A8
  // data integrity: the word written at symbolic position f_ptr is the word read there
  reg f_full_w; reg [W-1:0] f_word;
  initial begin f_full_w = 1'b0; f_word = 0; end
  always @(posedge wclk) if (!wrst && wr && wbin == f_ptr) begin f_full_w <= 1'b1; f_word <= w_data; end
  // f_ptr holds a word between its write and its read: then the array entry equals the recorded word
  wire f_live = f_full_w && (f_off < fill);
  always @(*) if (f_live) assert (mem[f_ptr[AW-1:0]] == f_word);
  always @(*) if (f_live && rbin == f_ptr && r_valid) assert (r_data == f_word);
`endif
endmodule
