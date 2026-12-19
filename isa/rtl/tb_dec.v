// Testbench of the generated decoder (tests/test_decoder_gen.py): reads N words from dec_in.hex, writes the
// legal bit of each and isa_csr to dec_out.txt.
module tb_dec;
  parameter REV = 0, N = 1;
  reg [31:0] mem [0:N-1]; reg [31:0] ir; wire legal; wire [31:0] isa_csr;
  integer i, fd;
  xcry_dec #(.REV(REV)) dut (.ir(ir), .legal(legal), .isa_csr(isa_csr));
  initial begin
    $readmemh("dec_in.hex", mem);
    fd = $fopen("dec_out.txt", "w");
    $fdisplay(fd, "%08x", isa_csr);
    for (i = 0; i < N; i = i + 1) begin ir = mem[i]; #1; $fdisplay(fd, "%0d", legal); end
    $fclose(fd); $finish;
  end
endmodule
