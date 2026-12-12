// Testbench for xcry_k1link (task 80): two links back to back through a lossy channel. Both sides send NF frames of
// 1..MAXB+1 beats; the channel corrupts (bad FCS) or drops frames with probability PBAD / PDROP per mille, and the MAC
// side randomly stalls. Checks: every frame arrives once, in order, with its data. Run: see rtl/README.md.
`timescale 1ns/1ps
module tb_k1link;
  parameter NF = 400, MAXB = 16, PBAD = 30, PDROP = 20, PSTALL = 100, SEED = 1;
  reg clk = 0, rst = 1; always #1 clk = !clk;
  integer seed = SEED;

  // ---------------- sources
  reg [511:0] ua_d, ub_d; reg ua_v, ub_v, ua_last, ub_last; wire ua_r, ub_r;
  wire [511:0] ra_d, rb_d; wire ra_v, rb_v, ra_last, rb_last, ra_first, rb_first;
  wire [511:0] ma_d, mb_d; wire ma_v, mb_v, ma_last, mb_last; reg ma_rdy, mb_rdy;
  reg [511:0] sa_d, sb_d; reg sa_v, sb_v, sa_last, sb_last, sa_err, sb_err;
  wire [31:0] a_tx, a_rep, a_good, a_drop, b_tx, b_rep, b_good, b_drop;

  xcry_k1link #(.MAXB(MAXB), .NODE(16'd0), .TMO(600)) A (.clk(clk), .rst(rst), .u_d(ua_d), .u_v(ua_v), .u_last(ua_last), .u_r(ua_r),
    .r_d(ra_d), .r_v(ra_v), .r_last(ra_last), .r_first(ra_first), .m_tdata(ma_d), .m_tvalid(ma_v), .m_tlast(ma_last), .m_tready(ma_rdy),
    .s_tdata(sa_d), .s_tvalid(sa_v), .s_tlast(sa_last), .s_tuser(sa_err), .c_tx_frames(a_tx), .c_replays(a_rep), .c_rx_good(a_good), .c_rx_drop(a_drop));
  xcry_k1link #(.MAXB(MAXB), .NODE(16'd1), .TMO(600)) B (.clk(clk), .rst(rst), .u_d(ub_d), .u_v(ub_v), .u_last(ub_last), .u_r(ub_r),
    .r_d(rb_d), .r_v(rb_v), .r_last(rb_last), .r_first(rb_first), .m_tdata(mb_d), .m_tvalid(mb_v), .m_tlast(mb_last), .m_tready(mb_rdy),
    .s_tdata(sb_d), .s_tvalid(sb_v), .s_tlast(sb_last), .s_tuser(sb_err), .c_tx_frames(b_tx), .c_replays(b_rep), .c_rx_good(b_good), .c_rx_drop(b_drop));

  // frame f of side s: header beat (dst node, len, addr = f), payload beat k = pattern
  function [511:0] pay(input integer s, input integer f, input integer k);
    pay = {16{f[15:0] ^ (s << 15), k[15:0] ^ 16'hA5A5}} ^ ({16{32'h9E3779B9}} * (f + 1));
  endfunction
  function [4:0] nbeats(input integer s, input integer f); nbeats = 1 + ((f * 7 + s * 3 + f / 5) % (MAXB + 1)); endfunction
  function [511:0] hdr(input integer s, input integer f);
    reg [127:0] h;
    begin
      h = 0; h[4] = 0; h[5] = 1; h[47:32] = 1 - s; h[68:64] = 5'd3; h[73:69] = 5'd6;
      h[85:74] = (nbeats(s, f) - 1) * 64; h[125:86] = f;
      hdr = 0; hdr[239:112] = h;
    end
  endfunction

  integer fa = 0, ka = 0, fb = 0, kb = 0;
  always @(posedge clk) if (!rst) begin
    if (ua_v && ua_r) begin if (ua_last) begin fa = fa + 1; ka = 0; end else ka = ka + 1; end
    if (ub_v && ub_r) begin if (ub_last) begin fb = fb + 1; kb = 0; end else kb = kb + 1; end
  end
  always_comb begin
    ua_v = fa < NF; ua_d = ka == 0 ? hdr(0, fa) : pay(0, fa, ka); ua_last = ka == nbeats(0, fa) - 1;
    ub_v = fb < NF; ub_d = kb == 0 ? hdr(1, fb) : pay(1, fb, kb); ub_last = kb == nbeats(1, fb) - 1;
  end

  // ---------------- lossy channels (one per direction): bad FCS or drop per frame, random MAC stalls
  reg bad_ab, drop_ab, bad_ba, drop_ba; reg new_ab = 1, new_ba = 1;
  always @(posedge clk) begin
    ma_rdy <= ($urandom(seed) % 1000) >= PSTALL; mb_rdy <= ($urandom(seed) % 1000) >= PSTALL;
    sb_v <= 0; sa_v <= 0;
    if (ma_v && ma_rdy) begin
      if (new_ab) begin bad_ab = ($urandom(seed) % 1000) < PBAD; drop_ab = ($urandom(seed) % 1000) < PDROP; end
      sb_v <= !drop_ab; sb_d <= ma_d; sb_last <= ma_last; sb_err <= ma_last && bad_ab; new_ab = ma_last;
    end
    if (mb_v && mb_rdy) begin
      if (new_ba) begin bad_ba = ($urandom(seed) % 1000) < PBAD; drop_ba = ($urandom(seed) % 1000) < PDROP; end
      sa_v <= !drop_ba; sa_d <= mb_d; sa_last <= mb_last; sa_err <= mb_last && bad_ba; new_ba = mb_last;
    end
  end

  // ---------------- checkers
  integer ga = 0, gb = 0, kra = 0, krb = 0, err = 0;
  always @(posedge clk) begin
    if (rb_v) begin                    // B receives A's frames
      if (krb == 0) begin
        if (rb_d[237:198] !== gb) begin err = err + 1; if (err < 5) $display("B: frame %0d expected, got %0d", gb, rb_d[237:198]); end
        if (rb_d[115:112] != 0) err = err + 1;                       // type DATA
        if (rb_d[111:96] !== 16'hB588) err = err + 1;                // EtherType
      end else if (rb_d !== pay(0, gb, krb)) begin err = err + 1; if (err < 5) $display("B: data frame %0d beat %0d", gb, krb); end
      if (rb_last) begin if (krb != nbeats(0, gb) - 1) err = err + 1; gb = gb + 1; krb = 0; end else krb = krb + 1;
    end
    if (ra_v) begin
      if (kra == 0) begin if (ra_d[237:198] !== ga) begin err = err + 1; if (err < 5) $display("A: frame %0d expected", ga); end end
      else if (ra_d !== pay(1, ga, kra)) err = err + 1;
      if (ra_last) begin if (kra != nbeats(1, ga) - 1) err = err + 1; ga = ga + 1; kra = 0; end else kra = kra + 1;
    end
  end

  integer cyc = 0, beats = 0;
  initial begin
    repeat (4) @(posedge clk); rst = 0;
    while ((ga < NF || gb < NF) && cyc < 400000) begin @(posedge clk); cyc = cyc + 1; end
    repeat (50) @(posedge clk);
    $display("K1LINK frames A->B %0d/%0d B->A %0d/%0d cycles %0d | A tx %0d replays %0d rx good %0d drop %0d | B tx %0d replays %0d rx good %0d drop %0d | errors %0d",
             gb, NF, ga, NF, cyc, a_tx, a_rep, a_good, a_drop, b_tx, b_rep, b_good, b_drop, err);
    if (gb == NF && ga == NF && err == 0) $display("PASS"); else $display("FAIL");
    $finish;
  end
endmodule
