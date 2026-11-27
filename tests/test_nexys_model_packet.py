import json
import tempfile
import unittest
from pathlib import Path

from boards.nexys_a7.check_model import BUNDLE, crc16, frame, golden_vectors
from tests.rtl_sim import requires_iverilog, simulate

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [
    "rtl/int8_affine_layer.sv",
    "rtl/int8_mlp_head_3layer.sv",
    "rtl/int8_two_head_mlp_3layer.sv",
    "rtl/generated/fpgafin_provisional_student.sv",
    "boards/nexys_a7/model_packet_engine.sv",
]
UART_SOURCES = [
    "boards/nexys_a7/uart_rx.sv",
    "boards/nexys_a7/uart_tx.sv",
    "boards/nexys_a7/model_uart_top.sv",
]


class ModelPacketTests(unittest.TestCase):
    def test_crc_known_check_and_layout(self):
        self.assertEqual(crc16(b"123456789"), 0x29B1)
        packet = frame(2, 0x1234, b"x")
        self.assertEqual(packet[:9], bytes.fromhex("a55a01023412010078"))
        self.assertEqual(packet[-2:], crc16(packet[2:-2]).to_bytes(2, "little"))

    @requires_iverilog
    def test_echo_identity_errors_and_send_stalls(self):
        bundle_sha = bytes.fromhex(json.loads(
            (BUNDLE / "model_manifest.json").read_text())["bundle_sha256"])
        bad_crc = bytearray(frame(1, 3, b"corrupt"))
        bad_crc[-1] ^= 1
        wrong_version = bytearray(frame(1, 4, b"v"))
        wrong_version[2] = 2
        wrong_version[-2:] = crc16(wrong_version[2:-2]).to_bytes(2, "little")
        # Declares 65 bytes; the payload hides a valid frame that must not be parsed.
        hidden = frame(1, 99, b"zz").ljust(65, b"\x00")
        oversized_body = bytes([1, 1, 6, 0, 65, 0]) + hidden
        oversized = b"\xA5\x5A" + oversized_body + crc16(oversized_body).to_bytes(2, "little")
        cases = [
            (frame(1, 1, b"\x00\xA5\x5A\xFF"), frame(0x81, 1, b"\x00\xA5\x5A\xFF")),
            (frame(3, 2), frame(0x83, 2, bundle_sha)),
            (bytes(bad_crc), frame(0xE0, 3, b"\x02")),
            (bytes(wrong_version), frame(0xE0, 4, b"\x03")),
            (frame(2, 5, b"x"), frame(0xE0, 5, b"\x04")),
            (oversized, frame(0xE0, 6, b"\x01")),
            (frame(1, 7, b"ok"), frame(0x81, 7, b"ok")),
        ]
        actions = []
        total = 0
        for index, (request, response) in enumerate(cases):
            for byte in request:
                actions.append(f"    send_byte(8'h{byte:02x});")
            total += len(response)
            actions.append(f"    wait(tx_count >= {total}); @(negedge clk);")
            start = total - len(response)
            for offset, byte in enumerate(response):
                actions.append(
                    f"    if(tx_buffer[{start + offset}] !== 8'h{byte:02x}) "
                    f"$fatal(1,\"protocol case {index} byte {offset}\");"
                )
        bench = """`timescale 1ns/1ps
module tb;
  reg clk=0,rst=1,rx_valid=0;
  reg [7:0] rx_data=0;
  wire [7:0] tx_data;
  wire tx_valid;
  wire [15:0] dropped_bytes;
  reg [7:0] tx_buffer[0:255];
  integer tx_count=0,clock_count=0;
  wire tx_ready=(clock_count%3)!=0;
  always #5 clk=~clk;
  always @(posedge clk) begin
    clock_count<=clock_count+1;
    if(!rst && tx_valid && tx_ready) begin
      tx_buffer[tx_count]<=tx_data;
      tx_count<=tx_count+1;
    end
  end
  nexys_model_packet_engine dut(.*);
  task send_byte(input [7:0] value);
    begin
      @(negedge clk); rx_data=value; rx_valid=1;
      @(negedge clk); rx_valid=0;
    end
  endtask
  initial begin
    repeat(3) @(negedge clk); rst=0;
""" + "\n".join(actions) + """
    if(dropped_bytes!==0) $fatal(1,"unexpected drops");
    $display("PASS protocol stalls and errors"); $finish;
  end
  initial begin #1000000; $fatal(1,"protocol timeout"); end
endmodule
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "tb.sv").write_text(bench)
            result = simulate(path, [*(ROOT / source for source in SOURCES), path / "tb.sv"],
                              top="tb", check=True)
            self.assertIn("PASS protocol stalls and errors", result.stdout)

    @requires_iverilog
    def test_all_105_golden_inputs_at_packet_boundary(self):
        _, vectors = golden_vectors(BUNDLE)
        self.assertEqual(len(vectors), 105)
        requests = b"".join(frame(2, i + 1, (i + 1).to_bytes(8, "little") + row)
                            for i, (row, _) in enumerate(vectors))
        answers = b"".join(answer for _, answer in vectors)
        self.assertEqual(len(requests), 105 * 68)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "requests.mem").write_text("\n".join(f"{x:02x}" for x in requests) + "\n")
            (path / "answers.mem").write_text("\n".join(f"{x:02x}" for x in answers) + "\n")
            bench = r'''`timescale 1ns/1ps
module tb;
  reg clk=0, rst=1, rx_valid=0;
  reg [7:0] rx_data=0;
  wire [7:0] tx_data;
  wire tx_valid;
  wire [15:0] dropped_bytes;
  reg [7:0] request_mem[0:7139], answer_mem[0:209], tx_buffer[0:2519];
  integer tx_count=0;
  integer i,j,k,base;
  reg [15:0] check_crc;
  always #5 clk=~clk;
  nexys_model_packet_engine dut(.*,.tx_ready(1'b1));
  always @(posedge clk) if (!rst && tx_valid) begin
    tx_buffer[tx_count] <= tx_data;
    tx_count <= tx_count+1;
  end
  function automatic [15:0] crc_byte(input [15:0] old_crc,input [7:0] value);
    reg [15:0] c;
    integer b;
    begin
      c=old_crc^{value,8'h00};
      for(b=0;b<8;b=b+1) c=c[15] ? (c<<1)^16'h1021 : c<<1;
      crc_byte=c;
    end
  endfunction
  initial begin
    $readmemh("REQUESTS",request_mem);
    $readmemh("ANSWERS",answer_mem);
    repeat(3) @(negedge clk);
    rst=0;
    for(i=0;i<105;i=i+1) begin
      for(j=0;j<68;j=j+1) begin
        @(negedge clk); rx_data=request_mem[i*68+j]; rx_valid=1;
        @(negedge clk); rx_valid=0;
      end
      wait(tx_count >= (i+1)*24);
      @(negedge clk);
      base=i*24;
      if(tx_buffer[base]!==8'ha5 || tx_buffer[base+1]!==8'h5a ||
         tx_buffer[base+2]!==8'h01 || tx_buffer[base+3]!==8'h82 ||
         tx_buffer[base+4]!==((i+1)&255) || tx_buffer[base+5]!==0 ||
         tx_buffer[base+6]!==14 || tx_buffer[base+7]!==0)
         $fatal(1,"header case %0d",i);
      for(k=0;k<8;k=k+1)
        if(tx_buffer[base+8+k]!==request_mem[i*68+8+k])
          $fatal(1,"timestamp case %0d",i);
      if(tx_buffer[base+16]!==answer_mem[i*2] ||
         tx_buffer[base+17]!==answer_mem[i*2+1])
         $fatal(1,"heads case %0d: %h %h",i,tx_buffer[base+16],tx_buffer[base+17]);
      if({tx_buffer[base+21],tx_buffer[base+20],tx_buffer[base+19],tx_buffer[base+18]}!==1738)
         $fatal(1,"cycle count case %0d: %0d",i,
                {tx_buffer[base+21],tx_buffer[base+20],tx_buffer[base+19],tx_buffer[base+18]});
      check_crc=16'hffff;
      for(k=2;k<22;k=k+1) check_crc=crc_byte(check_crc,tx_buffer[base+k]);
      if({tx_buffer[base+23],tx_buffer[base+22]}!==check_crc)
         $fatal(1,"response CRC case %0d",i);
    end
    if(dropped_bytes!==0) $fatal(1,"unexpected dropped bytes");
    $display("PASS 105 model packets"); $finish;
  end
  initial begin #10000000; $fatal(1,"packet test timeout"); end
endmodule
'''.replace("REQUESTS", (path / "requests.mem").as_posix()).replace(
                "ANSWERS", (path / "answers.mem").as_posix())
            (path / "tb.sv").write_text(bench)
            result = simulate(path, [*(ROOT / source for source in SOURCES), path / "tb.sv"],
                              top="tb")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PASS 105 model packets", result.stdout)

    @requires_iverilog
    def test_uart_model_composition_for_zero_vector(self):
        _, vectors = golden_vectors(BUNDLE)
        self.assertEqual(vectors[0][0], bytes(50))
        request = frame(2, 7, (123).to_bytes(8, "little") + vectors[0][0])
        bench = r'''`timescale 1ns/1ps
module tb;
  reg clk=0,resetn=0,host_tx=1;
  wire board_tx;
  wire [1:0] led;
  reg [7:0] request_mem[0:67],response[0:23];
  integer i,j;
  reg [15:0] check_crc;
  localparam integer CPB=16;
  always #5 clk=~clk;
  fpgafin_nexys_model_uart_top #(.CLOCKS_PER_BIT(CPB)) dut(
    .CLK100MHZ(clk),.CPU_RESETN(resetn),.UART_TXD_IN(host_tx),
    .UART_RXD_OUT(board_tx),.LED(led));
  task send_byte(input [7:0] value);
    integer b;
    begin
      host_tx=0; repeat(CPB) @(negedge clk);
      for(b=0;b<8;b=b+1) begin
        host_tx=value[b]; repeat(CPB) @(negedge clk);
      end
      host_tx=1; repeat(CPB) @(negedge clk);
    end
  endtask
  task receive_byte(output [7:0] value);
    integer b;
    begin
      wait(board_tx==0);
      repeat(CPB+CPB/2) @(negedge clk);
      for(b=0;b<8;b=b+1) begin
        value[b]=board_tx; repeat(CPB) @(negedge clk);
      end
      if(board_tx!==1) $fatal(1,"bad stop bit");
      @(negedge clk);
    end
  endtask
  function automatic [15:0] crc_byte(input [15:0] old_crc,input [7:0] value);
    reg [15:0] c;
    integer b;
    begin
      c=old_crc^{value,8'h00};
      for(b=0;b<8;b=b+1) c=c[15] ? (c<<1)^16'h1021 : c<<1;
      crc_byte=c;
    end
  endfunction
  initial begin
    $readmemh("REQUESTS",request_mem);
    repeat(5) @(negedge clk); resetn=1;
    repeat(5) @(negedge clk);
    for(i=0;i<68;i=i+1) send_byte(request_mem[i]);
  end
  initial begin
    repeat(10) @(negedge clk);
    for(j=0;j<24;j=j+1) receive_byte(response[j]);
    if(response[0]!==8'ha5 || response[1]!==8'h5a ||
       response[2]!==1 || response[3]!==8'h82 ||
       response[4]!==7 || response[5]!==0 || response[6]!==14 || response[7]!==0)
       $fatal(1,"UART response header mismatch");
    if(response[8]!==123 || response[9]!==0 ||
       response[16]!==8'h7f || response[17]!==8'ha7)
       $fatal(1,"UART model result mismatch");
    check_crc=16'hffff;
    for(j=2;j<22;j=j+1) check_crc=crc_byte(check_crc,response[j]);
    if({response[23],response[22]}!==check_crc) $fatal(1,"UART response CRC mismatch");
    if(led[1]!==0) $fatal(1,"unexpected ingress drops");
    $display("PASS UART model composition"); $finish;
  end
  initial begin #1000000; $fatal(1,"UART model timeout"); end
endmodule
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "requests.mem").write_text("\n".join(f"{x:02x}" for x in request) + "\n")
            (path / "tb.sv").write_text(
                bench.replace("REQUESTS", (path / "requests.mem").as_posix()))
            result = simulate(path, [*(ROOT / source for source in SOURCES + UART_SOURCES),
                                     path / "tb.sv"], top="tb", check=True)
            self.assertIn("PASS UART model composition", result.stdout)


if __name__ == "__main__":
    unittest.main()
