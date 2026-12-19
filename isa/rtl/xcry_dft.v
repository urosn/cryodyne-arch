// Xcry DFT (P-018): JTAG test access port (IEEE 1149.1) and the synchronisers of the DFT crossings.
//
// The chip has two clock domains after P-018: clk (everything that existed before) and tck (this TAP only).
// Every signal that crosses goes through xcry_sync2 (two flip-flops in the receiving domain); lint_cdc.py checks
// that no other block is clocked by tck and that tck appears only in this file. The multi-bit crossings
// (tile disable mask, tile select, MBIST failing address) are quasi-static: they change only while the tiles
// concerned are stopped (disable mask, select) or after MBIST has finished (address), so bits never need to
// arrive in the same cycle. Firmware and the test program must keep that rule (P-018, rule R4).
//
// Instructions (IR = 4 bits, captures 0001 as 1149.1 requires):
//   0001 IDCODE     32 bits, read only
//   1000 DFT_CTRL   6 bits  [0] mbist_go (a rising edge starts MBIST on every stopped tile), [5:1] tile_sel
//   1001 TILE_DIS   NT bits tiles switched off by JTAG (ORed with the fuse mask fuse_dis of the chip top)
//   1010 MBIST_STAT 2*NT bits read only: [NT-1:0] done, [2NT-1:NT] fail
//   1011 MBIST_ADDR 36 bits read only, tile tile_sel: [31:0] first failing line, [35:32] element (bit 3 = background)
//   1111 BYPASS     1 bit (also every unused code)
// Boundary scan of the pins (EXTEST, SAMPLE / PRELOAD) is left to the DFT tool, which inserts the boundary register
// around the pad ring; the codes 0000 and 0010 are kept free for it.
module xcry_sync2 #(parameter W = 1) (input clk, input rst, input [W-1:0] d, output [W-1:0] q);
  reg [W-1:0] s0, s1;
  always @(posedge clk) begin
    if (rst) begin s0 <= 0; s1 <= 0; end else begin s0 <= d; s1 <= s0; end
  end
  assign q = s1;
`ifdef FORMAL
  initial begin s0 = 0; s1 = 0; end                    // formal start state = after reset
`endif
endmodule

module xcry_dft_tap #(parameter NT = 24, parameter [31:0] IDCODE = 32'h0014_E001) (
  input tck, input tms, input tdi, input trst_n, output reg tdo, output reg tdo_en,
  // registers held in the tck domain (to be synchronised by the user)
  output reg mbist_go, output reg [4:0] tile_sel, output reg [NT-1:0] tile_dis,
  // status (already synchronised into tck)
  input [NT-1:0] mb_done, input [NT-1:0] mb_fail, input [35:0] mb_addr
);
  localparam [3:0] TLR = 4'd0, RTI = 4'd1, SDR = 4'd2, CDR = 4'd3, SHDR = 4'd4, E1DR = 4'd5, PDR = 4'd6,
                   E2DR = 4'd7, UDR = 4'd8, SIR = 4'd9, CIR = 4'd10, SHIR = 4'd11, E1IR = 4'd12, PIR = 4'd13,
                   E2IR = 4'd14, UIR = 4'd15;
  localparam [3:0] I_IDCODE = 4'b0001, I_CTRL = 4'b1000, I_DIS = 4'b1001, I_STAT = 4'b1010, I_ADDR = 4'b1011;
  localparam DRW = (2 * NT > 36) ? 2 * NT : 36;
  reg [3:0] s, ir, irs;
  reg [DRW-1:0] dr;
  // ---- state machine (1149.1 figure 6-1)
  always @(posedge tck or negedge trst_n) begin
    if (!trst_n) s <= TLR;
    else case (s)
      TLR: s <= tms ? TLR : RTI;     RTI: s <= tms ? SDR : RTI;
      SDR: s <= tms ? SIR : CDR;     CDR: s <= tms ? E1DR : SHDR;
      SHDR: s <= tms ? E1DR : SHDR;  E1DR: s <= tms ? UDR : PDR;
      PDR: s <= tms ? E2DR : PDR;    E2DR: s <= tms ? UDR : SHDR;
      UDR: s <= tms ? SDR : RTI;     SIR: s <= tms ? TLR : CIR;
      CIR: s <= tms ? E1IR : SHIR;   SHIR: s <= tms ? E1IR : SHIR;
      E1IR: s <= tms ? UIR : PIR;    PIR: s <= tms ? E2IR : PIR;
      E2IR: s <= tms ? UIR : SHIR;   UIR: s <= tms ? SDR : RTI;
      default: s <= TLR;
    endcase
  end
  // length of the selected data register
  function integer drlen(input [3:0] i);
    case (i)
      I_IDCODE: drlen = 32; I_CTRL: drlen = 6; I_DIS: drlen = NT; I_STAT: drlen = 2 * NT; I_ADDR: drlen = 36;
      default: drlen = 1;
    endcase
  endfunction
  integer k;
  always @(posedge tck or negedge trst_n) begin
    if (!trst_n) begin
      ir <= I_IDCODE; irs <= 0; dr <= 0; mbist_go <= 1'b0; tile_sel <= 0; tile_dis <= 0;
    end else begin
      case (s)
        TLR: begin ir <= I_IDCODE; mbist_go <= 1'b0; tile_sel <= 0; tile_dis <= 0; end
        CIR: irs <= 4'b0001;
        SHIR: irs <= {tdi, irs[3:1]};
        UIR: ir <= irs;
        CDR: begin
          dr <= 0;
          case (ir)
            I_IDCODE: dr[31:0] <= IDCODE;
            I_CTRL: dr[5:0] <= {tile_sel, mbist_go};
            I_DIS: dr[NT-1:0] <= tile_dis;
            I_STAT: dr[2*NT-1:0] <= {mb_fail, mb_done};
            I_ADDR: dr[35:0] <= mb_addr;
            default: dr[0] <= 1'b0;
          endcase
        end
        SHDR: begin
          // shift right; TDI enters at the top bit of the selected register
          for (k = 0; k < DRW - 1; k = k + 1) dr[k] <= dr[k + 1];
          dr[DRW-1] <= 1'b0;
          dr[drlen(ir) - 1] <= tdi;
        end
        UDR: case (ir)
          I_CTRL: begin mbist_go <= dr[0]; tile_sel <= dr[5:1]; end
          I_DIS: tile_dis <= dr[NT-1:0];
          default: ;
        endcase
        default: ;
      endcase
    end
  end
  // TDO changes on the falling edge of TCK (1149.1 4.5)
  always @(negedge tck or negedge trst_n) begin
    if (!trst_n) begin tdo <= 1'b0; tdo_en <= 1'b0; end
    else begin
      tdo <= (s == SHIR) ? irs[0] : dr[0];
      tdo_en <= (s == SHIR) || (s == SHDR);
    end
  end
endmodule
