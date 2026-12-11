// Xcry 0.3.7 RTL (task 20f): network on chip of the K1 tile array, COLS x ROWS mesh (6 x 4, D-009: 192 bytes per
// cycle per link and direction).
//
// Flit = {edge, mask[NT-1:0], payload[W-1:0]}. mask = destination tiles (several bits: multicast); edge = 1 sends
// a unicast flit out of the mesh at the router of its tile bit, through the north port in row 0 and the south port
// in row ROWS-1 (LPDDR5X controllers sit there, xcrysim noc.py: columns 0, 2, 3, 5, controller k < 4 north).
// Routing is XY with a multicast tree: at router (x, y) the destinations split into east (column > x), west
// (column < x), and in its own column north (row < y), south (row > y) and local. A head flit goes to every output
// whose share of the mask is not empty; outputs that are free take their share at once and the rest of the mask
// stays at the head (partial forwarding), so a busy branch does not hold the others. Each output arbitrates round
// robin among the inputs. Flits are self-contained (address and byte count in the payload), so no wormhole state;
// flits of one source to one destination keep their order (one path, FIFO buffers).
// Three meshes of this router make the K1 NoC (xcry_nif.v): data (W = 1536 + header), read requests and
// acknowledgements. Data sinks always drain, requests wait only for the data mesh and acknowledgements sink into
// counters, so the protocol cannot deadlock.
module xcry_noc_router #(parameter W = 64, parameter DEPTH = 2, parameter X = 0, parameter Y = 0,
                         parameter COLS = 6, parameter ROWS = 4) (
  input clk, input rst,
  input [5*(W+COLS*ROWS+1)-1:0] in_flit, input [4:0] in_valid, output [4:0] in_ready,
  output reg [5*(W+COLS*ROWS+1)-1:0] out_flit, output reg [4:0] out_valid, input [4:0] out_ready
);
  localparam NT = COLS * ROWS, F = W + NT + 1, AW = DEPTH > 1 ? $clog2(DEPTH) : 1, ME = Y * COLS + X;
  // ---------------- input FIFOs (the head mask shrinks as branches are served)
  reg [F-1:0] mem [0:5*DEPTH-1];
  reg [AW:0] cnt [0:4]; reg [AW-1:0] rd [0:4], wr [0:4];
  wire [F-1:0] head [0:4];
  genvar p;
  generate for (p = 0; p < 5; p = p + 1) begin : hd
    assign head[p] = mem[p * DEPTH + rd[p]];
    assign in_ready[p] = cnt[p] != DEPTH;
  end endgenerate
  // ---------------- per input: share of the head mask for each output
  reg [NT-1:0] share [0:4][0:4];
  integer i, o, t;
  always @* begin
    for (i = 0; i < 5; i = i + 1) begin
      for (o = 0; o < 5; o = o + 1) share[i][o] = {NT{1'b0}};
      if (cnt[i] != 0)
        for (t = 0; t < NT; t = t + 1)
          if (head[i][W + t]) begin
            if (t % COLS > X) share[i][1][t] = 1'b1;
            else if (t % COLS < X) share[i][2][t] = 1'b1;
            else if (t / COLS < Y) share[i][3][t] = 1'b1;
            else if (t / COLS > Y) share[i][4][t] = 1'b1;
            else if (head[i][F-1]) share[i][Y == 0 ? 3 : 4][t] = 1'b1;   // leave the mesh at the edge
            else share[i][0][t] = 1'b1;
          end
    end
  end
  // ---------------- round robin per output
  reg [2:0] last [0:4]; reg [2:0] gi [0:4]; reg [4:0] gv;
  integer k, c, ao;
  always @* begin
    for (ao = 0; ao < 5; ao = ao + 1) begin
      gv[ao] = 1'b0; gi[ao] = 3'd0;
      for (k = 1; k <= 5; k = k + 1) begin
        c = (last[ao] + k) % 5;
        if (!gv[ao] && share[c][ao] != 0 && (!out_valid[ao] || out_ready[ao])) begin gv[ao] = 1'b1; gi[ao] = c; end
      end
    end
  end
  // remaining mask of each head after this cycle's grants
  reg [NT-1:0] rem [0:4]; reg [4:0] pop;
  integer ri, ro;
  always @* begin
    for (ri = 0; ri < 5; ri = ri + 1) begin
      rem[ri] = head[ri][W +: NT];
      for (ro = 0; ro < 5; ro = ro + 1) if (gv[ro] && gi[ro] == ri) rem[ri] = rem[ri] & ~share[ri][ro];
      pop[ri] = cnt[ri] != 0 && rem[ri] == 0;
    end
  end
  integer si, so;
  always @(posedge clk) begin
    for (si = 0; si < 5; si = si + 1) begin
      if (rst) begin cnt[si] <= 0; rd[si] <= 0; wr[si] <= 0; end
      else begin
        if (in_valid[si] && in_ready[si]) begin
          mem[si * DEPTH + wr[si]] <= in_flit[si * F +: F];
          wr[si] <= (wr[si] == DEPTH - 1) ? 0 : wr[si] + 1;
        end
        if (pop[si]) rd[si] <= (rd[si] == DEPTH - 1) ? 0 : rd[si] + 1;
        else if (cnt[si] != 0) mem[si * DEPTH + rd[si]][W +: NT] <= rem[si];
        cnt[si] <= cnt[si] + (in_valid[si] && in_ready[si]) - pop[si];
      end
    end
    for (so = 0; so < 5; so = so + 1) begin
      if (rst) begin out_valid[so] <= 1'b0; last[so] <= 3'd4; end
      else if (gv[so]) begin
        out_flit[so * F +: F] <= {head[gi[so]][F-1], share[gi[so]][so], head[gi[so]][W-1:0]};
        out_valid[so] <= 1'b1; last[so] <= gi[so];
      end else if (out_ready[so]) out_valid[so] <= 1'b0;
    end
  end
endmodule

// The mesh: tile ports (local port of router t = y * COLS + x) and the north / south edge ports of every column.
module xcry_noc #(parameter W = 64, parameter DEPTH = 2, parameter COLS = 6, parameter ROWS = 4) (
  input clk, input rst,
  input [COLS*ROWS*(W+COLS*ROWS+1)-1:0] t_in, input [COLS*ROWS-1:0] t_in_v, output [COLS*ROWS-1:0] t_in_r,
  output [COLS*ROWS*(W+COLS*ROWS+1)-1:0] t_out, output [COLS*ROWS-1:0] t_out_v, input [COLS*ROWS-1:0] t_out_r,
  input [2*COLS*(W+COLS*ROWS+1)-1:0] e_in, input [2*COLS-1:0] e_in_v, output [2*COLS-1:0] e_in_r,     // [0, COLS): north
  output [2*COLS*(W+COLS*ROWS+1)-1:0] e_out, output [2*COLS-1:0] e_out_v, input [2*COLS-1:0] e_out_r
);
  localparam NT = COLS * ROWS, F = W + NT + 1;
  wire [5*F-1:0] ri [0:NT-1], ro [0:NT-1];
  wire [4:0] riv [0:NT-1], rir [0:NT-1], rov [0:NT-1], ror [0:NT-1];
  genvar x, y;
  generate for (y = 0; y < ROWS; y = y + 1) begin : gy
    for (x = 0; x < COLS; x = x + 1) begin : gx
      localparam T = y * COLS + x;
      xcry_noc_router #(.W(W), .DEPTH(DEPTH), .X(x), .Y(y), .COLS(COLS), .ROWS(ROWS)) r (.clk(clk), .rst(rst),
        .in_flit(ri[T]), .in_valid(riv[T]), .in_ready(rir[T]), .out_flit(ro[T]), .out_valid(rov[T]), .out_ready(ror[T]));
      // local
      assign ri[T][0 +: F] = t_in[T*F +: F]; assign riv[T][0] = t_in_v[T]; assign t_in_r[T] = rir[T][0];
      assign t_out[T*F +: F] = ro[T][0 +: F]; assign t_out_v[T] = rov[T][0]; assign ror[T][0] = t_out_r[T];
      // east (1) <-> west (2) of the next column
      if (x < COLS - 1) begin : ge
        assign ri[T][1*F +: F] = ro[T+1][2*F +: F]; assign riv[T][1] = rov[T+1][2]; assign ror[T+1][2] = rir[T][1];
      end else begin : ge0
        assign ri[T][1*F +: F] = {F{1'b0}}; assign riv[T][1] = 1'b0;
      end
      if (x > 0) begin : gw
        assign ri[T][2*F +: F] = ro[T-1][1*F +: F]; assign riv[T][2] = rov[T-1][1]; assign ror[T-1][1] = rir[T][2];
      end else begin : gw0
        assign ri[T][2*F +: F] = {F{1'b0}}; assign riv[T][2] = 1'b0;
      end
      if (x == 0) begin : gwr assign ror[T][2] = 1'b1; end
      if (x == COLS - 1) begin : ger assign ror[T][1] = 1'b1; end
      // north (3) <-> south (4) of the row above; edges are the mesh ports
      if (y > 0) begin : gn
        assign ri[T][3*F +: F] = ro[T-COLS][4*F +: F]; assign riv[T][3] = rov[T-COLS][4]; assign ror[T-COLS][4] = rir[T][3];
      end else begin : gn0
        assign ri[T][3*F +: F] = e_in[x*F +: F]; assign riv[T][3] = e_in_v[x]; assign e_in_r[x] = rir[T][3];
        assign e_out[x*F +: F] = ro[T][3*F +: F]; assign e_out_v[x] = rov[T][3]; assign ror[T][3] = e_out_r[x];
      end
      if (y < ROWS - 1) begin : gs
        assign ri[T][4*F +: F] = ro[T+COLS][3*F +: F]; assign riv[T][4] = rov[T+COLS][3]; assign ror[T+COLS][3] = rir[T][4];
      end else begin : gs0
        assign ri[T][4*F +: F] = e_in[(COLS+x)*F +: F]; assign riv[T][4] = e_in_v[COLS+x]; assign e_in_r[COLS+x] = rir[T][4];
        assign e_out[(COLS+x)*F +: F] = ro[T][4*F +: F]; assign e_out_v[COLS+x] = rov[T][4]; assign ror[T][4] = e_out_r[COLS+x];
      end
    end
  end endgenerate
endmodule
