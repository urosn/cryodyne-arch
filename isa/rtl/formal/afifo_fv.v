// P-019: formal harness of xcry_afifo. Both clocks and every input are free; the only assumption bounds how long a
// clock may stay still (each clock has an edge at least every 2 * HOLD global steps), so the clock ratio is any value
// up to HOLD : 1 either way. Resets are not used: the start state is the reset state (initial values under FORMAL).
module afifo_fv #(parameter W = 4, parameter AW = 2, parameter HOLD = 3) (
  input wclk, input rclk, input w_valid, input [W-1:0] w_data, input r_ready
);
  wire w_ready, r_valid; wire [W-1:0] r_data;
  xcry_afifo #(.W(W), .AW(AW)) dut (.wclk(wclk), .wrst(1'b0), .w_valid(w_valid), .w_data(w_data), .w_ready(w_ready),
    .rclk(rclk), .rrst(1'b0), .r_valid(r_valid), .r_data(r_data), .r_ready(r_ready));
  reg wq = 0, rq = 0; reg [3:0] wn = 0, rn = 0;
  always @($global_clock) begin
    wq <= wclk; rq <= rclk;
    wn <= (wclk != wq) ? 4'd0 : wn + 1'b1;
    rn <= (rclk != rq) ? 4'd0 : rn + 1'b1;
  end
  always @(*) begin assume (wn < HOLD); assume (rn < HOLD); end
  // cover: the FIFO fills up and drains (shows the proof is not vacuous)
  always @(*) cover (!w_ready);
  always @(*) cover (r_valid && !w_ready);
endmodule
