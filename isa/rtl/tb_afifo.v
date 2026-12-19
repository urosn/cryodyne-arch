// Testbench for xcry_afifo (P-019): two unrelated clocks, random valid / ready on both sides, a counting sequence
// through the FIFO; every word must arrive once, in order. Three clock ratios (write faster, read faster, near
// equal with drift). Prints "AFIFO RESULT n errors".
module tb_afifo;
  localparam W = 32, AW = 2, N = 3000;
  integer errors = 0, cfg;
  reg wclk = 0, rclk = 0, wrst = 1, rrst = 1;
  real wh, rh;                                         // half periods (ns)
  always begin #(wh) wclk = ~wclk; end
  always begin #(rh) rclk = ~rclk; end
  reg w_valid = 0; reg [W-1:0] w_data = 0; wire w_ready;
  wire r_valid; wire [W-1:0] r_data; reg r_ready = 0;
  xcry_afifo #(.W(W), .AW(AW)) dut (.wclk(wclk), .wrst(wrst), .w_valid(w_valid), .w_data(w_data), .w_ready(w_ready),
    .rclk(rclk), .rrst(rrst), .r_valid(r_valid), .r_data(r_data), .r_ready(r_ready));
  integer sent, got, seed;
  // writer: offers the next number with probability ~3/4
  always @(posedge wclk) begin
    if (wrst) begin w_valid <= 0; w_data <= 0; sent <= 0; end
    else begin
      if (w_valid && w_ready) begin sent <= sent + 1; w_data <= w_data + 1; end
      w_valid <= (sent + (w_valid && w_ready) < N) && ($random(seed) % 4 != 0);
    end
  end
  // reader: ready with probability ~2/3, checks order
  always @(posedge rclk) begin
    if (rrst) begin r_ready <= 0; got <= 0; end
    else begin
      if (r_valid && r_ready) begin
        if (r_data !== got) begin
          if (errors < 5) $display("  cfg %0d: expected %0d got %0d", cfg, got, r_data);
          errors = errors + 1;
        end
        got <= got + 1;
      end
      r_ready <= ($random(seed) % 3 != 0);
    end
  end
  initial begin
    seed = 7;
    for (cfg = 0; cfg < 3; cfg = cfg + 1) begin
      wh = (cfg == 0) ? 2.0 : (cfg == 1) ? 7.3 : 5.0;
      rh = (cfg == 0) ? 6.1 : (cfg == 1) ? 2.2 : 5.13;
      wrst = 1; rrst = 1;
      #200; wrst = 0; #13; rrst = 0;
      wait (got == N);
      #200;
      if (r_valid) begin $display("  cfg %0d: FIFO not empty at the end", cfg); errors = errors + 1; end
      $display("cfg %0d (write half period %0.1f ns, read %0.2f ns): %0d words in order", cfg, wh, rh, got);
    end
    $display("AFIFO RESULT %0d errors", errors);
    $finish;
  end
  initial begin #5000000; $display("timeout"); $display("AFIFO RESULT 1 errors"); $finish; end
endmodule
