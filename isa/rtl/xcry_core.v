// Xcry 0.3.7 RTL (task 20i): tile core with the Xcry decoder.
//
// Prototype core: RV32IM plus the F subset the examples use (flw / fsw, fadd / fsub / fmul / fdiv, fmin / fmax,
// fsgnj (fmv.s), feq / flt / fle, fcvt.w.s / fcvt.s.w, fmv.w.x), csrrw / csrrs, wfi; multi-cycle, no pipeline
// (fetch + execute, ~2 cycles per instruction; xcrysim core_cpi = 1). The product would take a verified core
// (CV32E40P / CVE2 with the CV-X-IF coprocessor interface) and keep only the Xcry decoder below.
// Xcry decoder (custom-0 / -1 / -2):
//   TD.SET / TD.LD / TD.ADV        descriptor registers td0..td7 (128 bits, TD.LD layout)
//   asynchronous orders            MX0 / MX1 (MX.*), DMA (DMA.*, NOC.*), STU (STU.GDN): the descriptors and
//                                  operands are captured at issue (as xcrysim Op.snap) and sent to the unit's
//                                  queue; the core stalls while the queue is full
//   V*                             handed to the VPU, the core waits (synchronous)
// Task 85 (chip revision E): parameter REV (0 = rev D, 1 = rev E). Rev E decodes VHIST, VCMPRS (Xcry_Zsparse),
// STU.DSCALE (Xcry_Zdgate), STU.GDN.V (Xcry_Zdelta), DMA.ROPE, DMA.ROPE2 (Xcry_Zkvrot); rev D traps them ILLEGAL,
// as xcrysim. DMA.GATHER / DMA.SCATTER with a row-index table (layout bit1) trap ILLEGAL in the DMA on rev D
// (parameter passed to xcry_dma).
// Legality (P-009, P6) comes from xcry_dec.v, generated from xcry.yaml by gen_decoder.py: a custom-0..3 word that
// is not in the instructions table, or whose extension REV lacks, traps ILLEGAL before any unit sees it. CSR
// xcry_isa (0x7CC) is xcry_dec's isa_csr. Hand-written below: what a legal instruction does and its operand rules.
//   SEM.WAIT / SEM.SIGNAL          tile semaphores; FENCE.ACC waits until all units are idle
//   SEM.SIGNAL.R, BAR (task 68)    sideband to the chip: sr_* (remote semaphore += 1, this chip only: x[8] = 1
//                                  with another chip traps) and bar_* (the chip's barrier unit releases all tiles
//                                  of the mask together); the product could carry both on the request mesh
//   STU.LD / ST / SCALE / RANK1 / DELTA / QRY (task 68): an order to the STU (o_op 1..6), then the core waits
//                                  until the STU is idle (synchronous)
// Instruction memory is a separate array (IMW words, loaded through im_*); data accesses go to the tile SRAM
// through one 64-byte port (line address, read data one cycle after the grant).
module xcry_core #(parameter IMW = 1024, parameter [4:0] TILE = 0, parameter NT = 24, parameter REV = 0) (
  input clk, input rst,
  input im_we, input [31:0] im_addr, input [31:0] im_data,
  // SRAM port
  output reg d_req, output reg d_we, output reg [31:0] d_addr, output reg [511:0] d_wdata, output reg [63:0] d_wbe,
  input d_gnt, input d_rvalid, input [511:0] d_rdata,
  // VPU (synchronous)
  output reg v_valid, output reg v_f3, output reg [6:0] v_f7, output reg [4:0] v_rd, output reg [4:0] v_rs1,
  output reg [4:0] v_rs2, output reg [31:0] v_xs1, output reg [31:0] v_xs2, output reg [31:0] v_fs1,
  output reg [127:0] v_td, input v_done, input v_wx, input v_wf, input [31:0] v_res, input v_trap,
  input [7:0] v_trap_code,
  // orders: unit 0 MX0, 1 MX1, 2 DMA, 3 STU
  output reg o_valid, output reg [1:0] o_unit, output reg [2:0] o_op, output reg [2:0] o_acc, output reg [3:0] o_w,
  output reg [4:0] o_s, output reg [31:0] o_x, output reg [31:0] o_f, output reg [6*128-1:0] o_td,
  output reg [NT-1:0] o_mc, input [3:0] o_ready,
  // semaphores
  output reg sw_req, output reg [4:0] sw_sem, input sw_grant, output reg sg_v, output reg [4:0] sg_s,
  input units_idle, input stu_idle,
  // task 68: remote semaphore and barrier (chip level)
  output reg sr_v, output reg [4:0] sr_t, output reg [4:0] sr_s, output reg bar_req, output reg [31:0] bar_mask,
  input bar_go,
  input [63:0] cyc, input [63:0] hpm7, input [63:0] mxbusy, input [63:0] dmabytes, input [63:0] hpm3,
  input [63:0] hpm4, input [63:0] hpm5,
  output reg halted, output reg trap_v, output reg [7:0] trap_code, output reg [31:0] pc
);
  reg [31:0] IM [0:IMW-1];
  always @(posedge clk) if (im_we) IM[im_addr] <= im_data;
  reg [31:0] X [0:31]; reg [31:0] F [0:31]; reg [127:0] TD [0:7];
  reg [31:0] csr_mcast, csr_wdog, csr_fcsr, csr_pwr;
  reg [63:0] hpm6;
  // ---------------- decode
  reg [31:0] ir;
  wire [6:0] opc = ir[6:0], f7 = ir[31:25]; wire [2:0] f3 = ir[14:12];
  wire [4:0] rd = ir[11:7], rs1 = ir[19:15], rs2 = ir[24:20];
  wire [31:0] x1 = (rs1 == 0) ? 32'd0 : X[rs1], x2 = (rs2 == 0) ? 32'd0 : X[rs2];
  wire [31:0] immi = {{20{ir[31]}}, ir[31:20]}, imms = {{20{ir[31]}}, ir[31:25], ir[11:7]};
  wire [31:0] immb = {{19{ir[31]}}, ir[31], ir[7], ir[30:25], ir[11:8], 1'b0};
  wire [31:0] immj = {{11{ir[31]}}, ir[31], ir[19:12], ir[20], ir[30:21], 1'b0};
  wire [31:0] immu = {ir[31:12], 12'd0};
  wire signed [31:0] sx1 = x1, sx2 = x2;
  wire [31:0] sdiv = sx1 / sx2, srem = sx1 % sx2, sra_i = sx1 >>> ir[24:20], sra_r = sx1 >>> x2[4:0];
  // 0.4.1: gornja polovina proizvoda (RV32M: MULH, MULHSU, MULHU); svi cinioci izricito prosireni na 64 bita
  wire [63:0] p_ss = {{32{x1[31]}}, x1} * {{32{x2[31]}}, x2};
  wire [63:0] p_su = {{32{x1[31]}}, x1} * {32'd0, x2};
  wire [63:0] p_uu = {32'd0, x1} * {32'd0, x2};
  // Xcry fields
  wire [2:0] a_op = ir[31:29]; wire [3:0] a_w = ir[28:25]; wire [4:0] a_s = ir[11:7];
  wire [3:0] i_sub = ir[31:28]; wire [7:0] i_arg = ir[27:20];
  // legality of custom-0..3 words and xcry_isa, generated from xcry.yaml (gen_decoder.py)
  wire dec_legal; wire [31:0] dec_isa;
  xcry_dec #(.REV(REV)) u_dec (.ir(ir), .legal(dec_legal), .isa_csr(dec_isa));
  // ---------------- FP units
  wire [31:0] fa = F[rs1], fb = F[rs2];
  wire [31:0] f_add, f_sub, f_mul, f_div;
  xcry_fadd_rn u_fa (.a(fa), .b(fb), .y(f_add));
  xcry_fadd_rn u_fs (.a(fa), .b({~fb[31], fb[30:0]}), .y(f_sub));
  xcry_fmul_rn u_fm (.a(fa), .b(fb), .y(f_mul));
  xcry_fdiv_rn u_fd (.a(fa), .b(fb), .y(f_div));
  wire f_lt = (fa[31] != fb[31]) ? (fa[31] && (fa[30:0] != 0 || fb[30:0] != 0)) : (fa[31] ? fa[30:0] > fb[30:0] : fa[30:0] < fb[30:0]);
  wire f_eq = fa == fb || (fa[30:0] == 0 && fb[30:0] == 0);
  // int -> FP32 (RNE) and FP32 -> int (RNE)
  function [31:0] i2f(input [31:0] v);
    reg s; reg [31:0] m; integer p, k; reg [31:0] q; reg g, st; begin
      s = v[31]; m = s ? -v : v;
      if (m == 0) i2f = 0;
      else begin
        p = 0; for (k = 0; k < 32; k = k + 1) if (m[k]) p = k;
        if (p <= 23) i2f = {s, 8'd127 + p[7:0], 23'((m << (23 - p)))};
        else begin
          q = m >> (p - 23); g = m[p - 24]; st = (p > 24) ? ((m & ((32'd1 << (p - 24)) - 1)) != 0) : 1'b0;
          if (g && (st || q[0])) q = q + 1;
          if (q[24]) begin q = q >> 1; p = p + 1; end
          i2f = {s, 8'd127 + p[7:0], q[22:0]};
        end
      end
    end
  endfunction
  function [31:0] f2i(input [31:0] f);
    reg [55:0] m; reg [31:0] q; integer e; reg g, st; begin
      e = f[30:23] - 127;
      if (f[30:23] == 0 || e < -1) f2i = 0;
      else if (e > 30) f2i = f[31] ? 32'h80000000 : 32'h7FFFFFFF;
      else begin
        m = {1'b1, f[22:0]} << 32;                 // value * 2^(55 - e)... integer part = m >> (55 - e)
        q = m >> (55 - e); g = m[54 - e]; st = (m & ((56'd1 << (54 - e)) - 1)) != 0;
        if (g && (st || q[0])) q = q + 1;
        f2i = f[31] ? -q : q;
      end
    end
  endfunction
  // ---------------- control
  localparam S_F = 0, S_X = 1, S_LD = 2, S_ST = 3, S_V = 4, S_O = 5, S_SEM = 6, S_FN = 7, S_H = 8, S_TDL = 9, S_SY = 10, S_BAR = 11;
  reg [3:0] st; reg [31:0] la; reg ldf; reg osync; reg [2:0] lf3;   // 0.4.2: lf3 = sirina i znak ucitavanja
  wire [31:0] npc = pc + 4;
  integer i;
  function [127:0] td_set(input [127:0] d, input [2:0] fld, input [31:0] v);
    begin
      td_set = d;
      case (fld)
        3'd0: td_set[31:0] = v;      3'd1: td_set[39:32] = v[7:0];  3'd2: td_set[55:40] = v[15:0];
        3'd3: td_set[71:56] = v[15:0]; 3'd4: td_set[95:72] = v[23:0]; 3'd5: td_set[99:96] = v[3:0];
        3'd6: td_set[103:100] = v[3:0]; default: td_set[127:104] = v[23:0];
      endcase
    end
  endfunction
  wire [39:0] adv = TD[rd][39:0] + {{8{x1[31]}}, x1};
  // CSR read
  reg [31:0] csr_rv;
  always @* case (ir[31:20])
    12'h7C0: csr_rv = {16'd0, NT[7:0], 3'd0, TILE};
    12'h7CC: csr_rv = dec_isa;                                    // xcry_isa (from xcry.yaml)
    12'h7C1: csr_rv = csr_fcsr; 12'h7C4: csr_rv = csr_pwr; 12'h7C6: csr_rv = csr_mcast; 12'h7C7: csr_rv = csr_wdog;
    12'h7D0, 12'hC00, 12'hB00: csr_rv = cyc[31:0]; 12'hC80, 12'hB80: csr_rv = cyc[63:32];
    12'h7D1: csr_rv = mxbusy[31:0]; 12'h7D2: csr_rv = dmabytes[31:0]; 12'h7D3: csr_rv = hpm3[31:0];
    12'h7D4: csr_rv = hpm4[31:0]; 12'h7D5: csr_rv = hpm5[31:0]; 12'h7D6: csr_rv = hpm6[31:0]; 12'h7D7: csr_rv = hpm7[31:0];
    default: csr_rv = 32'd0;
  endcase
  task wx(input [4:0] r, input [31:0] v); begin if (r != 0) X[r] <= v; end endtask
  // 0.4.2: pc <= pc keeps the issue PC of the trapping instruction (spec: xcry_epc); before, traps raised in S_X
  // reported pc + 4, because S_X had already scheduled pc <= npc
  task trap(input [7:0] c); begin trap_v <= 1'b1; trap_code <= c; st <= S_H; halted <= 1'b1; pc <= pc; end endtask
  always @(posedge clk) begin
    trap_v <= 1'b0; sg_v <= 1'b0; sr_v <= 1'b0; v_valid <= 1'b0; o_valid <= 1'b0; d_req <= d_req;
    if (rst) begin
      pc <= 0; st <= S_F; halted <= 1'b0; d_req <= 1'b0; sw_req <= 1'b0; hpm6 <= 0; bar_req <= 1'b0; osync <= 1'b0;
      csr_mcast <= 0; csr_wdog <= 0; csr_fcsr <= 0; csr_pwr <= 0;
      for (i = 0; i < 32; i = i + 1) begin X[i] <= 0; F[i] <= 0; end
      for (i = 0; i < 8; i = i + 1) TD[i] <= 0;
    end else case (st)
      S_F: begin ir <= IM[pc[31:2]]; st <= S_X; end
      S_X: begin
        st <= S_F; pc <= npc;
        case (opc)
          7'h37: wx(rd, immu);                                           // lui
          7'h17: wx(rd, pc + immu);                                      // auipc
          7'h6F: begin wx(rd, npc); pc <= pc + immj; end                 // jal
          7'h67: begin wx(rd, npc); pc <= (x1 + immi) & ~32'd1; end      // jalr
          7'h63: begin                                                   // branches
            if ((f3 == 0 && x1 == x2) || (f3 == 1 && x1 != x2) || (f3 == 4 && $signed(x1) < $signed(x2)) ||
                (f3 == 5 && $signed(x1) >= $signed(x2)) || (f3 == 6 && x1 < x2) || (f3 == 7 && x1 >= x2))
              pc <= pc + immb;
          end
          7'h13: case (f3)                                               // OP-IMM
            3'd0: wx(rd, x1 + immi); 3'd2: wx(rd, {31'd0, $signed(x1) < $signed(immi)}); 3'd3: wx(rd, {31'd0, x1 < immi});
            3'd4: wx(rd, x1 ^ immi); 3'd6: wx(rd, x1 | immi); 3'd7: wx(rd, x1 & immi);
            3'd1: wx(rd, x1 << ir[24:20]);
            default: wx(rd, ir[30] ? sra_i : x1 >> ir[24:20]);
          endcase
          7'h33: if (f7 == 7'h01) case (f3)                              // M
              3'd0: wx(rd, x1 * x2);
              3'd1: wx(rd, p_ss[63:32]);
              3'd2: wx(rd, p_su[63:32]);
              3'd3: wx(rd, p_uu[63:32]);
              3'd4: wx(rd, (x2 == 0) ? 32'hFFFFFFFF : sdiv);
              3'd5: wx(rd, (x2 == 0) ? 32'hFFFFFFFF : x1 / x2);
              3'd6: wx(rd, (x2 == 0) ? x1 : srem);
              3'd7: wx(rd, (x2 == 0) ? x1 : x1 % x2);
              default: trap(8'h01);
            endcase else case (f3)
              3'd0: wx(rd, f7[5] ? x1 - x2 : x1 + x2); 3'd1: wx(rd, x1 << x2[4:0]);
              3'd2: wx(rd, {31'd0, $signed(x1) < $signed(x2)}); 3'd3: wx(rd, {31'd0, x1 < x2});
              3'd4: wx(rd, x1 ^ x2); 3'd6: wx(rd, x1 | x2); 3'd7: wx(rd, x1 & x2);
              default: wx(rd, f7[5] ? sra_r : x1 >> x2[4:0]);
            endcase
          7'h03, 7'h07: begin                                            // lb, lh, lw, lbu, lhu, flw
            if ((opc[2] && f3 != 3'd2) || f3 == 3'd3 || f3 > 3'd5) trap(8'h01);
            else if (((f3[1:0] == 2'd1) && (x1 + immi) & 1) || ((f3[1:0] == 2'd2) && (x1 + immi) & 3)) trap(8'h04);
            else begin
              la <= x1 + immi; ldf <= opc[2]; lf3 <= f3; st <= S_LD; pc <= pc;
              d_req <= 1'b1; d_we <= 1'b0; d_addr <= (x1 + immi) >> 6;
            end
          end
          7'h23, 7'h27: begin                                            // sb, sh, sw, fsw
            if ((opc[2] && f3 != 3'd2) || f3 > 3'd2) trap(8'h01);
            else if ((f3 == 3'd1 && (x1 + imms) & 1) || (f3 == 3'd2 && (x1 + imms) & 3)) trap(8'h04);
            else begin
              st <= S_ST; pc <= pc; d_req <= 1'b1; d_we <= 1'b1; d_addr <= (x1 + imms) >> 6;
              d_wdata <= {480'd0, opc[2] ? F[rs2] : x2} << ((x1 + imms) & 63) * 8;
              d_wbe <= (f3 == 3'd0 ? 64'h1 : f3 == 3'd1 ? 64'h3 : 64'hF) << ((x1 + imms) & 63);
            end
          end
          7'h0F: ;                                                       // fence: pristupi jezgra su vec redom
          7'h53: case (f7)                                               // OP-FP
            7'h00: F[rd] <= f_add; 7'h04: F[rd] <= f_sub; 7'h08: F[rd] <= f_mul; 7'h0C: F[rd] <= f_div;
            7'h10: F[rd] <= (f3 == 0) ? {fb[31], fa[30:0]} : (f3 == 1) ? {~fb[31], fa[30:0]} : {fa[31] ^ fb[31], fa[30:0]};
            7'h14: F[rd] <= (f3 == 0) ? (f_lt ? fa : fb) : (f_lt ? fb : fa);
            7'h50: wx(rd, {31'd0, (f3 == 2) ? f_eq : (f3 == 1) ? f_lt : (f_lt || f_eq)});
            7'h60: wx(rd, f2i(fa));
            7'h68: F[rd] <= i2f(x1);
            7'h78: F[rd] <= x1;
            7'h70: wx(rd, fa);
            default: trap(8'h01);
          endcase
          7'h73: begin                                                   // SYSTEM
            if (ir == 32'h10500073) begin st <= S_H; halted <= 1'b1; end   // wfi
            else if (ir == 32'h00000073) trap(8'h0B);                    // 0.4.2: ecall
            else if (ir == 32'h00100073) trap(8'h0C);                    // 0.4.2: ebreak
            else if (f3 == 3'd1 || f3 == 3'd2) begin                       // csrrw / csrrs
              wx(rd, csr_rv);
              if (f3 == 3'd1 || rs1 != 0)
                case (ir[31:20])
                  12'h7C6: csr_mcast <= (f3 == 1) ? x1 : csr_mcast | x1;
                  12'h7C7: csr_wdog <= (f3 == 1) ? x1 : csr_wdog | x1;
                  12'h7C1: csr_fcsr <= (f3 == 1) ? x1 : csr_fcsr | x1;
                  12'h7C4: csr_pwr <= (f3 == 1) ? x1 : csr_pwr | x1;
                  12'h7C5, 12'h7C8, 12'h7C9: trap(8'h01);
                  default: ;
                endcase
            end else trap(8'h01);
          end
          7'h0B: if (!dec_legal) trap(8'h01); else case (f3)              // custom-0
            3'd0: case (i_sub)
              4'd0: TD[rd] <= td_set(TD[rd], i_arg[2:0], x1);
              4'd1: begin st <= S_TDL; pc <= pc; d_req <= 1'b1; d_we <= 1'b0; d_addr <= x1 >> 6; la <= x1; end
              4'd2: TD[rd][39:0] <= adv;
              default: trap(8'h01);
            endcase
            3'd1: if (a_op >= 3'd4 && (rs1 > 5'd5 || (a_op == 3'd5 && rs2 > 5'd6))) trap(8'h05);  // ROPE: td+1, td+2 exist
                  else order(2'd2, (a_op == 0) ? 3'd0 : (a_op == 1) ? 3'd1 : (a_op == 4) ? 3'd6 : (a_op == 5) ? 3'd7 : 3'd2);
            default: order(f3 == 3'd2 ? 2'd0 : 2'd1, a_op);              // MX0 (2), MX1 (3)
          endcase
          7'h2B: if (!dec_legal) trap(8'h01);                              // VHIST, VCMPRS only on rev E
          else begin                                                     // custom-1: VPU
            st <= S_V; pc <= pc;
            v_valid <= 1'b1; v_f3 <= f3[0]; v_f7 <= f7; v_rd <= rd; v_rs1 <= rs1; v_rs2 <= rs2;
            // rev E: VHIST takes f[rs2] (fs1) and f[rs2+1] (xs2); VCMPRS takes x[rd] (xs1) and x[rs2] (xs2)
            v_xs1 <= (f3 == 3'd1 && f7 == 7'd11) ? ((rd == 0) ? 32'd0 : X[rd]) : x1;
            v_xs2 <= (f3 == 3'd1 && f7 == 7'd10) ? F[rs2 + 5'd1] : x2;
            v_fs1 <= ((f3 == 0 && f7 >= 8 && f7 <= 11) || (f3 == 3'd1 && f7 == 7'd10)) ? F[rs2] : F[rs1];
            v_td <= TD[rs1[2:0]];
          end
          7'h5B: if (!dec_legal) trap(8'h01); else case (f3)              // custom-2
            3'd1: case (i_sub)
              4'd0: if (i_arg[4:0] != 0) begin st <= S_SEM; pc <= pc; sw_req <= 1'b1; sw_sem <= i_arg[4:0]; end
              4'd1: begin sg_v <= i_arg[4:0] != 0; sg_s <= i_arg[4:0]; end
              4'd4: begin st <= S_FN; pc <= pc; end
              4'd2: if (x1[8] && x1[7:5] != 0) trap(8'h01);              // SEM.SIGNAL.R (task 68): one chip
                    else begin sr_v <= i_arg[4:0] != 0; sr_t <= x1[4:0]; sr_s <= i_arg[4:0]; end
              4'd3: begin st <= S_BAR; pc <= pc; bar_req <= 1'b1; bar_mask <= x1; end   // BAR (task 68)
              default: trap(8'h01);
            endcase
            3'd2: order(2'd2, (a_op == 0) ? 3'd4 : 3'd5);                // NOC.SEND, NOC.MCAST
            3'd3: if (rs1 > 3) trap(8'h05);                              // STU.GDN, STU.GDN.V (rev E)
                  else begin order(2'd3, 3'd0); o_acc <= {2'b0, a_op[0]}; end
            3'd0: if (f7 == 7'd6 && (rd != 0 || rs2 != 0)) trap(8'h01);  // STU.DSCALE (rev E): rd, rs2 reserved
                  else sorder(f7[2:0] + 3'd1);                           // STU synchronous ops (task 68)
            default: trap(8'h01);
          endcase
          default: trap(8'h01);
        endcase
      end
      S_LD, S_TDL: begin
        if (d_gnt) d_req <= 1'b0;
        if (d_rvalid) begin
          if (st == S_TDL) TD[rd] <= d_rdata >> (la[5:0] * 8);
          else if (ldf) F[rd] <= d_rdata >> (la[5:0] * 8);
          else case (lf3)                                              // 0.4.2: sirina i prosirenje znaka
            3'd0: wx(rd, {{24{d_rdata[la[5:0] * 8 + 7]}}, d_rdata[la[5:0] * 8 +: 8]});
            3'd1: wx(rd, {{16{d_rdata[la[5:0] * 8 + 15]}}, d_rdata[la[5:0] * 8 +: 16]});
            3'd4: wx(rd, {24'd0, d_rdata[la[5:0] * 8 +: 8]});
            3'd5: wx(rd, {16'd0, d_rdata[la[5:0] * 8 +: 16]});
            default: wx(rd, d_rdata >> (la[5:0] * 8));
          endcase
          st <= S_F; pc <= npc;
        end
      end
      S_ST: if (d_gnt) begin d_req <= 1'b0; st <= S_F; pc <= npc; end
      S_V: if (v_done) begin
        if (v_trap) trap(v_trap_code != 0 ? v_trap_code : 8'h05);   // 0.4.2: VPU javlja svoj kod (ILLEGAL, SHAPE)
        else begin
          if (v_wx) wx(rd, v_res);
          if (v_wf) F[rd] <= v_res;
          st <= S_F; pc <= npc;
        end
      end
      S_O: begin                                                         // order waits for room in its queue
        hpm6 <= hpm6 + 1;
        if (o_ready[o_unit]) begin st <= osync ? S_SY : S_F; pc <= osync ? pc : npc; osync <= 1'b0; end
        else o_valid <= 1'b1;
      end
      S_SEM: begin
        hpm6 <= hpm6 + 1;
        if (sw_grant) begin sw_req <= 1'b0; st <= S_F; pc <= npc; end
      end
      S_FN: if (units_idle && !o_valid) begin st <= S_F; pc <= npc; end else hpm6 <= hpm6 + 1;
      S_SY: if (stu_idle) begin st <= S_F; pc <= npc; end else hpm6 <= hpm6 + 1;   // STU sync op done
      S_BAR: if (bar_go) begin bar_req <= 1'b0; st <= S_F; pc <= npc; end else hpm6 <= hpm6 + 1;
      default: ;                                                         // halted
    endcase
  end
  // STU synchronous op (task 68): o_td = td[rs1], td[rs2], td[rd]; o_f = f[rs1] (SCALE) or f[rd] (RANK1, DELTA)
  task sorder(input [2:0] op);
    begin
      st <= S_O; pc <= pc; osync <= 1'b1; o_valid <= 1'b1; o_unit <= 2'd3; o_op <= op; o_w <= 0; o_s <= 0;
      o_acc <= 0; o_mc <= 0; o_x <= 0; o_f <= (op == 3'd3) ? F[rs1] : F[rd];
      o_td <= 0; o_td[127:0] <= TD[rs1[2:0]]; o_td[255:128] <= TD[rs2[2:0]]; o_td[383:256] <= TD[rd[2:0]];
    end
  endtask
  // issue an order: capture the operands now (as xcrysim at issue)
  task order(input [1:0] unit, input [2:0] op);
    begin
      st <= S_O; pc <= pc; o_valid <= 1'b1; o_unit <= unit; o_op <= op; o_w <= a_w; o_s <= a_s;
      o_acc <= rs2[2:0]; o_mc <= csr_mcast[NT-1:0];
      o_x <= x1 | ((unit < 2 && op == 0) ? 32'd64 : 32'd0);
      o_f <= (unit < 2 && op == 0 && !x1[6]) ? 32'h3F800000 : F[rs2];
      o_td <= 0;
      if (unit < 2) begin
        if (op == 0) begin o_td[127:0] <= 0; o_td[255:128] <= TD[x1[5:3]]; o_td[383:256] <= TD[x1[11:9]]; o_td[511:384] <= TD[x1[15:13]]; end
        else if (op != 3'd2 && op != 3'd4) o_td[127:0] <= TD[rs1[2:0]];   // SWAP, ZERO: no descriptor
      end else if (unit == 2) begin
        o_td[127:0] <= TD[rs1[2:0]]; o_td[255:128] <= TD[rs2[2:0]];
        o_td[383:256] <= (op == 1) ? TD[rs1[2:0] + 3'd1] : TD[rs2[2:0] + 3'd1];
        o_td[511:384] <= TD[rs1[2:0] + 3'd1]; o_td[639:512] <= TD[rs1[2:0] + 3'd2];   // rev E: positions, cos / sin
      end else begin
        o_td[127:0] <= TD[rs1[2:0]]; o_td[255:128] <= TD[rs1[2:0] + 1]; o_td[383:256] <= TD[rs1[2:0] + 2];
        o_td[511:384] <= TD[rs1[2:0] + 3]; o_td[639:512] <= TD[rs1[2:0] + 4]; o_td[767:640] <= TD[rs2[2:0]];
      end
    end
  endtask
endmodule
