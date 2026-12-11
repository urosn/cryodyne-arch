// Xcry 0.3.7 (tasks 20e / 20j): behavioural stub of one LPDDR5X controller at a mesh edge port (simulation only;
// the product buys the controller and PHY IP). It owns the 256-byte granules with offset[10:8] == K. Data flits
// are writes (then an acknowledgement to ackto); read requests are answered with data flits after LAT cycles.
// Bandwidth: a token bucket of BPC8 / 8 bytes per cycle for reads and writes together (1213 / 8 B/cycle at
// 1024 bit x 8533 MT/s / 0.9 GHz shared by 8 controllers, xcry.yaml lpddr_bytes_per_cycle).
// Storage: mem[] holds this controller's granules, local byte address = {offset[39:11], offset[7:0]}.
module xcry_mc_stub #(parameter NT = 24, parameter K = 0, parameter SIZE = 1 << 20, parameter LAT = 0,
                      parameter BPC8 = 1213) (
  input clk, input rst,
  input [1596+NT:0] d_in, input d_in_v, output d_in_r,          // data mesh, from the edge
  output [1596+NT:0] d_out, output d_out_v, input d_out_r,      // data mesh, into the edge
  input [124+NT:0] q_in, input q_in_v, output q_in_r,           // read requests
  output reg [8+NT:0] k_out, output reg k_out_v, input k_out_r, // acknowledgements
  input dump                                                     // simulation: write mcK_out.hex
);
  localparam WD = 1596, FD = WD + NT + 1, RQ = 8;
  reg [7:0] mem [0:SIZE-1];
  integer bucket, i, cyc;
  function [31:0] la(input [39:0] off); la = {off[39:11], off[7:0]}; endfunction
  // response queue
  reg [FD-1:0] rq [0:RQ-1]; integer rt [0:RQ-1]; integer rn;
  assign d_out = rq[0]; assign d_out_v = rn != 0 && rt[0] <= cyc;
  wire [39:0] wa = d_in[1575:1536]; wire [7:0] wn = d_in[1583:1576];
  wire [4:0] wto = d_in[1594:1590]; wire wack = d_in[1595];
  assign d_in_r = d_in_v && bucket >= wn * 8 && (!wack || !k_out_v || k_out_r);
  wire [7:0] qn = q_in[47:40];
  assign q_in_r = q_in_v && !d_in_v && bucket >= qn * 8 && rn < RQ - 1;
  reg [1535:0] rd; reg [FD-1:0] fl;
  reg [8*16-1:0] fn;
  initial begin
    for (i = 0; i < SIZE; i = i + 1) mem[i] = 8'd0;
    $sformat(fn, "mc%0d.hex", K); $readmemh(fn, mem);
  end
  always @(posedge dump) begin $sformat(fn, "mc%0d_out.hex", K); $writememh(fn, mem); end
  always @(posedge clk) begin
    if (rst) begin bucket = 0; rn = 0; k_out_v <= 0; cyc = 0; end
    else begin
      cyc = cyc + 1;
      if (bucket < 4 * 192 * 8) bucket = bucket + BPC8;
      if (d_out_v && d_out_r) begin
        for (i = 0; i < RQ - 1; i = i + 1) begin rq[i] = rq[i+1]; rt[i] = rt[i+1]; end
        rn = rn - 1;
      end
      if (d_in_r) begin
        for (i = 0; i < 192; i = i + 1) if (i < wn) mem[la(wa + i)] = d_in[i*8 +: 8];
        bucket = bucket - wn * 8;
        if (wack) begin k_out_v <= 1'b1; k_out <= {1'b0, {{(NT-1){1'b0}}, 1'b1} << wto, wn}; end
        else if (k_out_r) k_out_v <= 1'b0;
      end else if (k_out_r) k_out_v <= 1'b0;
`ifdef DBG
      if (d_out_v) $display("%0t MC%0d out v r=%0d mask=%h", $time, K, d_out_r, d_out[FD-2:WD]);
      if (d_in_r) $display("%0t MC%0d write a=%h n=%0d", $time, K, wa, wn);
      if (q_in_r) $display("%0t MC%0d read a=%h n=%0d mask=%h", $time, K, q_in[39:0], qn, q_in[71:48]);
`endif
      if (q_in_r) begin
        rd = 0;
        for (i = 0; i < 192; i = i + 1) if (i < qn) rd[i*8 +: 8] = mem[la(q_in[39:0] + i)];
        // data flit to rmask / redge at raddr, s / last, ack to ackto
        fl = {q_in[72], q_in[71:48], 1'b1, q_in[123:119], q_in[118], q_in[117:113], qn, q_in[112:73], rd};
        rq[rn] = fl; rt[rn] = cyc + LAT; rn = rn + 1;
        bucket = bucket - qn * 8;
      end
    end
  end
endmodule
