// Xcry DFT (P-018): memory BIST controller of one tile. March C- over every line of the tile SRAM
// (NB banks x DEPTH lines of LW bits), two data backgrounds (solid 0 / 1 and checkerboard 55.. / AA..),
// 20 operations per line in all:
//   E0 up (w0)  E1 up (r0, w1)  E2 up (r1, w0)  E3 down (r0, w1)  E4 down (r1, w0)  E5 up (r0)
// ("0" = background, "1" = its complement). It detects stuck-at, transition and most coupling faults between
// cells and between neighbouring bits of a line (checkerboard pass).
//
// Model of the product: here the controller is one more client of the SRAM arbiter (port 24 of xcry_tile), so the
// behavioural xcry_sram stays as it is. In the product the memory compiler's macros come with a BIST interface
// (or the DFT tool inserts a collar around each macro), the controller drives the macros directly and its result
// also feeds row repair (spare rows / columns of the macro). The RTL rule that P-018 fixes is the same in both:
// every SRAM is reachable from a BIST controller while the tile is stopped, and the result leaves the tile.
//
// start: one-cycle pulse, honoured only when enable = 1 (tile core and units held in reset). Results stay until the
// next start: done, fail (sticky), fail_addr = line address of the first failing read, fail_elem = its element
// (bit 3 = background).
module xcry_mbist #(parameter NB = 32, parameter DEPTH = 1280, parameter LW = 512) (
  input clk, input rst, input start, input enable,
  output reg req, output reg we, output reg [31:0] addr, output reg [LW-1:0] wdata,
  input gnt, input rvalid, input [LW-1:0] rdata,
  output reg busy, output reg done, output reg fail, output reg [31:0] fail_addr, output reg [3:0] fail_elem
);
  localparam [31:0] LAST = NB * DEPTH - 1;
  localparam S_IDLE = 2'd0, S_ISSUE = 2'd1, S_READ = 2'd2;
  reg [1:0] st;
  reg [2:0] el;               // element 0..5
  reg op;                     // operation inside the element (0, 1)
  reg bg;                     // background: 0 solid, 1 checkerboard
  reg [31:0] a;               // current line
  wire [LW-1:0] pat0 = bg ? {(LW/8){8'h55}} : {LW{1'b0}};
  // per element: number of operations, direction, and for each operation read / write and data (0 or 1)
  wire two = (el >= 3'd1) && (el <= 3'd4);
  wire down = (el == 3'd3) || (el == 3'd4);
  wire is_rd = (el == 3'd0) ? 1'b0 : (el == 3'd5) ? 1'b1 : (op == 1'b0);
  // data value of the operation: E0 w0, E1 r0 w1, E2 r1 w0, E3 r0 w1, E4 r1 w0, E5 r0
  wire val = (el == 3'd1 || el == 3'd3) ? op : (el == 3'd2 || el == 3'd4) ? ~op : 1'b0;
  wire [LW-1:0] pat = val ? ~pat0 : pat0;
  wire last_op = two ? op : 1'b1;
  wire last_addr = down ? (a == 32'd0) : (a == LAST);
  always @(posedge clk) begin
    if (rst) begin
      st <= S_IDLE; req <= 1'b0; we <= 1'b0; addr <= 0; wdata <= 0; busy <= 1'b0; done <= 1'b0; fail <= 1'b0;
      fail_addr <= 0; fail_elem <= 0; el <= 0; op <= 0; bg <= 0; a <= 0;
    end else begin
      case (st)
        S_IDLE: if (start && enable) begin
          busy <= 1'b1; done <= 1'b0; fail <= 1'b0; fail_addr <= 0; fail_elem <= 0;
          el <= 0; op <= 0; bg <= 0; a <= 0; st <= S_ISSUE;
        end
        S_ISSUE: if (!req) begin
          req <= 1'b1; we <= !is_rd; addr <= a; wdata <= pat;
        end else if (gnt) begin
          req <= 1'b0;
          if (we) st <= S_ISSUE; else st <= S_READ;
          if (we) begin
            // advance after a write (reads advance in S_READ); next element starts at LAST if it runs down
            if (!last_op) op <= 1'b1;
            else begin
              op <= 1'b0;
              if (!last_addr) a <= down ? a - 1 : a + 1;
              else if (el != 3'd5) begin el <= el + 1; a <= (el == 3'd2 || el == 3'd3) ? LAST : 32'd0; end
            end
          end
        end
        S_READ: if (rvalid) begin
          if (rdata != pat && !fail) begin fail <= 1'b1; fail_addr <= a; fail_elem <= {bg, el}; end
          st <= S_ISSUE;
          if (!last_op) op <= 1'b1;
          else begin
            op <= 1'b0;
            if (!last_addr) a <= down ? a - 1 : a + 1;
            else if (el != 3'd5) begin el <= el + 1; a <= (el == 3'd2 || el == 3'd3) ? LAST : 32'd0; end
            else if (!bg) begin bg <= 1'b1; el <= 0; a <= 0; end
            else begin st <= S_IDLE; busy <= 1'b0; done <= 1'b1; end
          end
        end
        default: st <= S_IDLE;
      endcase
    end
  end
endmodule
