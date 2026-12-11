// Xcry 0.3.2 RTL: FP32 helpers for the accumulator port (truncating, no NaN / infinity handling).
// int2fp: signed fixed-point value v * 2^x  ->  FP32.     fadd: FP32 + FP32 -> FP32.
module xcry_int2fp #(parameter W = 46) (input signed [W-1:0] v, input signed [10:0] x, output reg [31:0] f);
  reg [W-1:0] m; integer i, msb; reg signed [12:0] e; reg [W-1:0] n;
  always @* begin
    m = 0; msb = 0; e = 0; n = 0;   // temporaries: no latch (20m lint)
    m = v[W-1] ? -v : v;
    msb = -1;
    for (i = 0; i < W; i = i + 1) if (m[i]) msb = i;
    if (msb < 0) f = 32'd0;
    else begin
      e = x + msb + 127;
      n = (msb >= 23) ? (m >> (msb - 23)) : (m << (23 - msb));
      if (e <= 0) f = 32'd0;
      else f = {v[W-1], e[7:0], n[22:0]};
    end
  end
endmodule

module xcry_fadd (input [31:0] a, input [31:0] b, output reg [31:0] y);
  reg [7:0] ea, eb, e; reg [26:0] ma, mb, ms; reg sa, sb, s; reg [8:0] d; integer i, msb;
  reg [27:0] sum;
  always @* begin
    e = 0; ma = 0; mb = 0; ms = 0; sa = 0; sb = 0; s = 0; d = 0; msb = 0; sum = 0;   // temporaries: no latch (20m lint)
    ea = a[30:23]; eb = b[30:23];
    if (ea == 0) y = b;
    else if (eb == 0) y = a;
    else begin
      // larger magnitude first; 3 guard bits
      if ({ea, a[22:0]} >= {eb, b[22:0]}) begin
        sa = a[31]; sb = b[31]; e = ea; d = ea - eb; ma = {1'b1, a[22:0], 3'b0}; mb = {1'b1, b[22:0], 3'b0};
      end else begin
        sa = b[31]; sb = a[31]; e = eb; d = eb - ea; ma = {1'b1, b[22:0], 3'b0}; mb = {1'b1, a[22:0], 3'b0};
      end
      mb = (d > 26) ? 27'd0 : (mb >> d);
      sum = (sa == sb) ? {1'b0, ma} + {1'b0, mb} : {1'b0, ma} - {1'b0, mb};
      s = sa;
      msb = -1;
      for (i = 0; i < 28; i = i + 1) if (sum[i]) msb = i;
      if (msb < 0) y = 32'd0;
      else begin
        // value = sum * 2^(e - 127 - 26); normalise to 24 bits (truncate)
        if (msb > 26) begin sum = sum >> 1; e = e + 8'd1; y = {s, e, sum[25:3]}; end
        else if ((26 - msb) >= e) y = 32'd0;
        else begin sum = sum << (26 - msb); e = e - (26 - msb); y = {s, e, sum[25:3]}; end
      end
    end
  end
endmodule

// FP32 multiply (truncating, no NaN / infinity / subnormals): used for the STU lane area estimate.
module xcry_fmul (input [31:0] a, input [31:0] b, output reg [31:0] y);
  reg [47:0] p; reg signed [9:0] e;
  always @* begin
    if (a[30:23] == 0 || b[30:23] == 0) y = 32'd0;
    else begin
      p = {1'b1, a[22:0]} * {1'b1, b[22:0]};
      e = a[30:23] + b[30:23] - 127;
      if (p[47]) begin p = p >> 1; e = e + 1; end
      y = (e <= 0) ? 32'd0 : {a[31] ^ b[31], e[7:0], p[45:23]};
    end
  end
endmodule

// One STU lane: registered FP32 multiply-add (S = a * S + b * x style step), for area only.
module xcry_stu_lane (input clk, input [31:0] a, input [31:0] b, input [31:0] c, output reg [31:0] y);
  reg [31:0] ra, rb, rc; wire [31:0] m, s;
  xcry_fmul mu (.a(ra), .b(rb), .y(m));
  xcry_fadd ad (.a(m), .b(rc), .y(s));
  always @(posedge clk) begin ra <= a; rb <= b; rc <= c; y <= s; end
endmodule

// Accumulator port of one column: int -> FP32, FP32 add, registered (area only).
module xcry_acc_col #(parameter W = 46) (input clk, input signed [W-1:0] v, input signed [10:0] x,
                                         input [31:0] old, input z, output reg [31:0] y);
  wire [31:0] f, s;
  xcry_int2fp #(.W(W)) cv (.v(v), .x(x), .f(f));
  xcry_fadd ad (.a(z ? 32'd0 : old), .b(f), .y(s));
  always @(posedge clk) y <= s;
endmodule
