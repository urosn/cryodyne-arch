// CRYODYNE K1 - procesni element (PE) sistolickog niza, weight-stationary, za procenu povrsine (korak 3).
// FP8 E4M3 x FP8 E4M3 -> proizvod se poravnava u fiksni zarez i sabira u parcijalnu sumu od 40 bita
// (akumulacija unutar MX bloka; FP32 akumulator je van niza). Senka registra tezine = dvostruki bafer.
// FP4X2=1: isti PE u FP4 (E2M1) rezimu racuna dva proizvoda po taktu (dvostruka brzina za NVFP4/MXFP4).
module pe #(parameter FP4X2 = 0) (
  input clk, input rst,
  input [7:0] a_in, input [15:0] psum_in, // psum_in koristi se kao gornji deo; vidi dole
  input [39:0] acc_in,
  input w_load, input w_swap, input [7:0] w_new, input mode_fp4,
  output reg [7:0] a_out, output reg [39:0] acc_out
);
  reg [7:0] w_act, w_shadow;
  always @(posedge clk) begin
    if (w_load) w_shadow <= w_new;
    if (w_swap) w_act <= w_shadow;
  end
  // FP8 E4M3 proizvod
  wire sa = a_in[7], sw = w_act[7];
  wire [3:0] ea = a_in[6:3], ew = w_act[6:3];
  wire [3:0] ma = {|ea, a_in[2:0]}, mw = {|ew, w_act[2:0]};
  wire [7:0] mp = ma * mw;
  wire [4:0] ep = ea + ew;                       // 0..30
  wire [39:0] fx = {32'd0, mp} << ep;            // poravnanje u fiksni zarez
  wire [39:0] p8 = (sa ^ sw) ? (~fx + 40'd1) : fx;
  wire [39:0] p;
  generate if (FP4X2) begin : g4
    // dva FP4 E2M1 proizvoda: nibl 0 i nibl 1 aktivacije i tezine
    wire [1:0] ma0 = {|a_in[2:1], a_in[0]}, mw0 = {|w_act[2:1], w_act[0]};
    wire [1:0] ma1 = {|a_in[6:5], a_in[4]}, mw1 = {|w_act[6:5], w_act[4]};
    wire [3:0] q0 = ma0 * mw0, q1 = ma1 * mw1;
    wire [2:0] e0 = a_in[2:1] + w_act[2:1], e1 = a_in[6:5] + w_act[6:5];
    wire [11:0] f0 = {8'd0, q0} << e0, f1 = {8'd0, q1} << e1;
    wire [12:0] s0 = (a_in[3] ^ w_act[3]) ? -{1'b0, f0} : {1'b0, f0};
    wire [12:0] s1 = (a_in[7] ^ w_act[7]) ? -{1'b0, f1} : {1'b0, f1};
    wire [39:0] p4 = {{27{s0[12]}}, s0} + {{27{s1[12]}}, s1};
    assign p = mode_fp4 ? p4 : p8;
  end else begin : g8
    assign p = p8;
  end endgenerate
  always @(posedge clk) begin
    if (rst) begin a_out <= 0; acc_out <= 0; end
    else begin a_out <= a_in; acc_out <= acc_in + p; end
  end
endmodule
