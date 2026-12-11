// Xcry 0.3.3: NoC router of the 6 x 4 mesh, for the area model (task 13, decision D-009).
// Five ports (0 local, 1 east, 2 west, 3 north, 4 south), XY routing, one flit of W bits per cycle per port,
// an input FIFO of DEPTH flits per port, round-robin arbitration per output, registered outputs,
// credit-free valid / ready handshake. D-009: W = 1536 (192 bytes per cycle per direction).
// Flit: {dest_y[2:0], dest_x[2:0], payload[W-1:0]}.
module xcry_router #(parameter W = 256, parameter DEPTH = 2, parameter MY_X = 2, parameter MY_Y = 1) (
    input  wire               clk,
    input  wire               rst,
    input  wire [5*(W+6)-1:0] in_flit,
    input  wire [4:0]         in_valid,
    output wire [4:0]         in_ready,
    output reg  [5*(W+6)-1:0] out_flit,
    output reg  [4:0]         out_valid,
    input  wire [4:0]         out_ready
);
    localparam F = W + 6;
    localparam AW = (DEPTH > 1) ? $clog2(DEPTH) : 1;

    // ---------------- input FIFOs
    reg  [F-1:0] mem [0:5*DEPTH-1];
    reg  [AW:0]  cnt [0:4];
    reg  [AW-1:0] rd [0:4];
    reg  [AW-1:0] wr [0:4];
    wire [F-1:0] head [0:4];
    wire [4:0]   nonempty;
    wire [4:0]   pop;
    genvar p;
    generate for (p = 0; p < 5; p = p + 1) begin : fifo
        assign head[p] = mem[p * DEPTH + rd[p]];
        assign nonempty[p] = cnt[p] != 0;
        assign in_ready[p] = cnt[p] != DEPTH;
        always @(posedge clk) begin
            if (rst) begin
                cnt[p] <= 0; rd[p] <= 0; wr[p] <= 0;
            end else begin
                if (in_valid[p] && in_ready[p]) begin
                    mem[p * DEPTH + wr[p]] <= in_flit[p * F +: F];
                    wr[p] <= (wr[p] == DEPTH - 1) ? 0 : wr[p] + 1;
                end
                if (pop[p]) rd[p] <= (rd[p] == DEPTH - 1) ? 0 : rd[p] + 1;
                cnt[p] <= cnt[p] + (in_valid[p] && in_ready[p]) - pop[p];
            end
        end
    end endgenerate

    // ---------------- XY route of each head flit
    reg [2:0] want [0:4];
    integer i;
    always @* begin
        for (i = 0; i < 5; i = i + 1) begin
            if (head[i][W +: 3] > MY_X)      want[i] = 1;
            else if (head[i][W +: 3] < MY_X) want[i] = 2;
            else if (head[i][W + 3 +: 3] > MY_Y) want[i] = 3;
            else if (head[i][W + 3 +: 3] < MY_Y) want[i] = 4;
            else want[i] = 0;
        end
    end

    // ---------------- round-robin arbiter and crossbar per output
    reg  [2:0] last  [0:4];
    reg  [2:0] grant [0:4];
    reg  [4:0] gv;
    integer o, k, c;
    always @* begin
        for (o = 0; o < 5; o = o + 1) begin
            grant[o] = 0; gv[o] = 0;
            for (k = 1; k <= 5; k = k + 1) begin
                c = (last[o] + k) % 5;
                if (!gv[o] && nonempty[c] && want[c] == o && (!out_valid[o] || out_ready[o])) begin
                    grant[o] = c; gv[o] = 1;
                end
            end
        end
    end
    generate for (p = 0; p < 5; p = p + 1) begin : popg
        assign pop[p] = (gv[0] && grant[0] == p) || (gv[1] && grant[1] == p) || (gv[2] && grant[2] == p) ||
                        (gv[3] && grant[3] == p) || (gv[4] && grant[4] == p);
    end endgenerate

    always @(posedge clk) begin
        for (o = 0; o < 5; o = o + 1) begin
            if (rst) begin
                out_valid[o] <= 0; last[o] <= 0;
            end else if (gv[o]) begin
                out_flit[o * F +: F] <= head[grant[o]];
                out_valid[o] <= 1;
                last[o] <= grant[o];
            end else if (out_ready[o]) begin
                out_valid[o] <= 0;
            end
        end
    end
endmodule
