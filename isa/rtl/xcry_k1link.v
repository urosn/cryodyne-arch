// Xcry 0.3.9 RTL (task 80, D-018): K1-link controller, prototype. Spec: isa/K1LINK.md.
//
// One link (one port). Upper side: the DMA hands whole frames as 512-bit beats; beat 0 is the header beat, later beats
// carry up to MAXB x 64 B of payload. Lower side: AXI-Stream to an Ethernet MAC (V80: the card's hard MAC; on the chip a
// 100GBASE-R MAC/PCS/RS-FEC or the raw 32G PCS). The MAC adds preamble and FCS and reports a bad FCS in s_tuser on the
// last beat; frames are never back-pressured on receive (as hard MACs), so this block keeps two receive buffers.
//
// Header beat (both modes): bytes 0..13 Ethernet II header (dst MAC 02:4B:31:00:node, src MAC, EtherType 0x88B5;
// zero in raw mode), bytes 14..29 the K1-link header (bits [239:112] of the beat):
//   type[3:0] vc[4] last[5] e2e[6] r[7] seq[19:8] ack[31:20] dst_node[47:32] src_node[63:48] dst_tile[68:64]
//   sem[73:69] len[85:74] addr[125:86]
// Reliability: Go-Back-N with 12-bit sequence numbers, replay buffer of RB frames, cumulative ack in every frame,
// ACK after ACKN good frames or ACKT idle cycles, one NAK per gap, replay of the whole window after TMO cycles.
// Not in the prototype: credits per virtual channel (receive overflow is a drop, recovered by Go-Back-N), the e2e
// table for switches, link training. These are listed in TASKS 78 / 80.
module xcry_k1link #(parameter MAXB = 16, parameter RB = 8, parameter ACKN = 4, parameter ACKT = 64,
                     parameter TMO = 2000, parameter ETH = 1, parameter [15:0] NODE = 16'd0) (
  input clk, input rst,
  // upper TX (frames from the DMA): u_d beat, beat 0 = header beat with the K1-link header (seq / ack filled here)
  input [511:0] u_d, input u_v, input u_last, output u_r,
  // upper RX (frames delivered in order, only good ones)
  output reg [511:0] r_d, output reg r_v, output reg r_last, output reg r_first,
  // MAC TX
  output reg [511:0] m_tdata, output reg m_tvalid, output reg m_tlast, input m_tready,
  // MAC RX (s_tuser on the last beat = bad FCS / LCRC)
  input [511:0] s_tdata, input s_tvalid, input s_tlast, input s_tuser,
  // counters
  output reg [31:0] c_tx_frames, output reg [31:0] c_replays, output reg [31:0] c_rx_good, output reg [31:0] c_rx_drop
);
  localparam NB = MAXB + 1;
  localparam [3:0] T_DATA = 4'd0, T_ACK = 4'd1, T_NAK = 4'd2;
  function [11:0] d12(input [11:0] a, input [11:0] b); d12 = a - b; endfunction

  // ---------------- replay buffer
  reg [511:0] rb [0:RB*NB-1];
  reg [4:0] rb_n [0:RB-1];                       // beats per slot
  reg [11:0] next_seq, send_seq, una;             // next to assign, next to send, oldest unacknowledged
  reg [4:0] u_beat;
  wire [11:0] inflight = d12(next_seq, una);
  assign u_r = (inflight < RB - 1) && !rst;
  integer i;
  always @(posedge clk) if (u_v && u_r) rb[(next_seq % RB) * NB + u_beat] <= u_d;

  // ---------------- RX state shared with TX (acks, naks)
  reg [11:0] rx_exp;                              // next expected sequence number
  reg ack_pend, nak_pend, nak_sent;
  reg [7:0] ack_cnt; reg [15:0] ack_tmr;
  reg rew_req; reg [11:0] rew_to;                 // rewind request from a NAK
  reg [11:0] peer_ack; reg peer_ack_v;            // ack seen on receive

  // ---------------- TX engine
  reg tx_busy; reg [4:0] tx_beat, tx_n; reg [11:0] tx_seq;
  reg [15:0] tmr;
  function [511:0] hdr_beat(input [511:0] b, input [3:0] ty, input [11:0] sq, input [11:0] ak);
    reg [127:0] h; reg [511:0] o;
    begin
      h = b[239:112]; h[3:0] = ty; h[19:8] = sq; h[31:20] = ak; h[63:48] = NODE;
      o = b; o[239:112] = h;
      if (ETH) begin
        o[47:0] = {h[39:32], h[47:40], 8'h00, 8'h31, 8'h4B, 8'h02};          // dst MAC 02:4B:31:00:nn:nn (byte 0 first)
        o[95:48] = {NODE[7:0], NODE[15:8], 8'h00, 8'h31, 8'h4B, 8'h02};      // src MAC
        o[111:96] = 16'hB588;                                                 // EtherType 0x88B5, network order
      end else o[111:0] = 112'd0;
      hdr_beat = o;
    end
  endfunction

  wire adv = !m_tvalid || m_tready;                // the output register can take a beat
  reg [11:0] una_nx, send_nx; reg ack_moves;
  always @(posedge clk) begin
    if (rst) begin
      next_seq <= 0; send_seq <= 0; una <= 0; u_beat <= 0; tx_busy <= 0; m_tvalid <= 0; m_tlast <= 0;
      tmr <= 0; c_tx_frames <= 0; c_replays <= 0; ack_pend <= 0; nak_pend <= 0; ack_cnt <= 0; ack_tmr <= 0;
    end else begin
      // accept a frame from the DMA into the replay buffer
      if (u_v && u_r) begin
        if (u_last) begin rb_n[next_seq % RB] <= u_beat + 1; next_seq <= next_seq + 1; u_beat <= 0; end
        else u_beat <= u_beat + 1;
      end
      // acknowledgements from the peer free the window
      una_nx = una; send_nx = send_seq;
      ack_moves = peer_ack_v && d12(peer_ack + 12'd1, una) != 0 && d12(peer_ack + 12'd1, una) <= d12(next_seq, una);
      if (ack_moves) una_nx = peer_ack + 12'd1;
      // ack scheduling
      if (rx_ack_ev) ack_cnt <= ack_cnt + 1;
      if (rx_nak_ev) nak_pend <= 1;
      if (ack_cnt >= ACKN || (ack_cnt != 0 && ack_tmr >= ACKT)) ack_pend <= 1;
      ack_tmr <= (ack_cnt != 0) ? ack_tmr + 1 : 0;
      // transmit
      if (adv) begin
        if (tx_busy) begin                            // next payload beat of the current data frame
          m_tdata <= rb[(tx_seq % RB) * NB + tx_beat]; m_tvalid <= 1; m_tlast <= tx_beat == tx_n - 1;
          if (tx_beat == tx_n - 1) tx_busy <= 0;
          tx_beat <= tx_beat + 1;
        end else if (nak_pend || ack_pend) begin       // control frame, one beat
          m_tdata <= hdr_beat(512'd0, nak_pend ? T_NAK : T_ACK, 12'd0, rx_exp - 12'd1); m_tvalid <= 1; m_tlast <= 1;
          if (nak_pend) nak_pend <= 0; else begin ack_pend <= 0; ack_cnt <= 0; end
        end else if (send_seq != next_seq && !rew_req && tmr < TMO) begin   // header beat of the next data frame
          m_tdata <= hdr_beat(rb[(send_seq % RB) * NB], T_DATA, send_seq, rx_exp - 12'd1);
          m_tvalid <= 1; m_tlast <= rb_n[send_seq % RB] == 1;
          tx_seq <= send_seq; tx_n <= rb_n[send_seq % RB]; tx_beat <= 1; tx_busy <= rb_n[send_seq % RB] != 1;
          send_nx = send_seq + 12'd1; c_tx_frames <= c_tx_frames + 1;
          ack_cnt <= 0; ack_pend <= 0;                 // the ack rides in this frame
        end else m_tvalid <= 0;
      end
      if (d12(send_nx, una_nx) > d12(next_seq, una_nx)) send_nx = una_nx;   // acked past the send point
      if (rew_req || tmr >= TMO) begin send_nx = una_nx; c_replays <= c_replays + 1; end
      tmr <= (ack_moves || una_nx == next_seq || rew_req || tmr >= TMO) ? 0 : tmr + 1;
      una <= una_nx; send_seq <= send_nx;
    end
  end

  // ---------------- RX engine: beats go into a FIFO of 2^FSL beats; a frame is committed after its last beat is
  // checked (good FCS, DATA, expected sequence number), otherwise the write pointer rolls back. A frame that would not
  // fit at its first beat is dropped (Go-Back-N recovers); delivery reads committed beats, one a cycle.
  localparam FSL = 6, FS = 1 << FSL;
  reg [511:0] fifo [0:FS-1]; reg fl [0:FS-1];
  reg [FSL:0] wp, cp, rp; reg [4:0] w_beat;
  reg [127:0] w_hdr; reg w_drop; reg r_new;
  reg rx_ack_ev, rx_nak_ev;
  wire [127:0] s_h = s_tdata[239:112];
  wire [127:0] h_cur = (w_beat == 0) ? s_h : w_hdr;
  wire [FSL:0] used = cp - rp;
  wire drop_now = (w_beat == 0) ? (FS - used < NB) : w_drop;
  wire good = s_tvalid && s_tlast && !s_tuser && !drop_now && h_cur[3:0] == T_DATA && h_cur[19:8] == rx_exp;
  always @(posedge clk) begin
    rx_ack_ev <= 0; rx_nak_ev <= 0; peer_ack_v <= 0; rew_req <= 0; r_v <= 0;
    if (rst) begin
      rx_exp <= 0; nak_sent <= 0; wp <= 0; cp <= 0; rp <= 0; w_beat <= 0; w_drop <= 0; r_new <= 1;
      c_rx_good <= 0; c_rx_drop <= 0; r_last <= 0; r_first <= 0;
    end else begin
      if (s_tvalid) begin
        if (w_beat == 0) begin w_hdr <= s_h; w_drop <= drop_now; end
        if (!drop_now && h_cur[3:0] == T_DATA) begin fifo[wp[FSL-1:0]] <= s_tdata; fl[wp[FSL-1:0]] <= s_tlast; end
        if (s_tlast) begin
          w_beat <= 0;
          if (!s_tuser) begin
            peer_ack <= h_cur[31:20]; peer_ack_v <= 1;
            if (h_cur[3:0] == T_NAK) begin rew_req <= 1; rew_to <= h_cur[31:20] + 12'd1; end
          end
          if (good) begin
            cp <= wp + 1; wp <= wp + 1;
            rx_exp <= rx_exp + 1; nak_sent <= 0; rx_ack_ev <= 1; c_rx_good <= c_rx_good + 1;
          end else begin
            wp <= cp;
            if (h_cur[3:0] == T_DATA) begin
              c_rx_drop <= c_rx_drop + 1;
              if (!nak_sent) begin nak_sent <= 1; rx_nak_ev <= 1; end
            end
          end
        end else begin
          w_beat <= w_beat + 1;
          if (!drop_now && h_cur[3:0] == T_DATA) wp <= wp + 1;
        end
      end
      // deliver committed beats, one a cycle
      if (rp != cp) begin
        r_v <= 1; r_d <= fifo[rp[FSL-1:0]]; r_last <= fl[rp[FSL-1:0]]; r_first <= r_new;
        r_new <= fl[rp[FSL-1:0]]; rp <= rp + 1;
      end
    end
  end
endmodule
