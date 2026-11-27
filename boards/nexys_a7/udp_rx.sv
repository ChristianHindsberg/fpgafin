// Ethernet II / IPv4 / UDP receive filter for the RMII byte stream.
//
// Accepts frames addressed to LOCAL_MAC (or broadcast) carrying an option-less
// IPv4 header, UDP, LOCAL_IP, and LOCAL_PORT. Payload bytes stream out
// cut-through as they arrive; ``payload_last`` marks the final payload byte
// using the UDP length, which is the "last byte in" instant for latency.
// The CRC verdict only arrives at the end of the frame (``frame_done`` with
// ``frame_good``), so consumers must treat a bad frame as a stream fault.
// The sender's MAC, IP, and port are captured from each accepted header for
// replies.
module udp_rx #(
    parameter logic [47:0] LOCAL_MAC = 48'h02_00_00_46_50_47,
    parameter logic [31:0] LOCAL_IP = 32'hC0_A8_01_80,     // 192.168.1.128
    parameter logic [15:0] LOCAL_PORT = 16'd5001
) (
    input  logic clk,
    input  logic rst,
    input  logic byte_valid,
    input  logic [7:0] byte_data,
    input  logic frame_start,
    input  logic frame_end,
    input  logic frame_good,
    output logic payload_valid,
    output logic [7:0] payload_data,
    output logic payload_first,
    output logic payload_last,
    output logic frame_done,           // one cycle after a matched frame ends
    output logic frame_ok,             // with frame_done
    output logic [47:0] peer_mac,
    output logic [31:0] peer_ip,
    output logic [15:0] peer_port
);
  localparam logic [15:0] ETHERTYPE_IPV4 = 16'h0800;
  localparam logic [7:0] IPV4_VERSION_IHL = 8'h45;   // IPv4, 5-word header (no options)
  localparam logic [7:0] IP_PROTO_UDP = 8'h11;
  localparam logic [15:0] UDP_HEADER_LENGTH = 16'd8;
  localparam logic [15:0] MAX_UDP_LENGTH = 16'd1480;   // 1500 byte MTU minus the 20 byte IPv4 header
  localparam logic [47:0] BROADCAST_MAC = 48'hFFFF_FFFF_FFFF;
  logic [10:0] index;
  logic matched;
  logic [47:0] dst_mac, src_mac;
  logic [31:0] src_ip, dst_ip;
  logic [15:0] ethertype, src_port, dst_port, udp_length;
  logic [7:0] version_ihl, protocol;
  logic [10:0] payload_end;
  logic header_match;          // header fields (bytes 0..41) select this frame
  assign header_match = (dst_mac == LOCAL_MAC || dst_mac == BROADCAST_MAC)
      && ethertype == ETHERTYPE_IPV4 && version_ihl == IPV4_VERSION_IHL
      && protocol == IP_PROTO_UDP
      && dst_ip == LOCAL_IP && dst_port == LOCAL_PORT
      && udp_length > UDP_HEADER_LENGTH && udp_length <= MAX_UDP_LENGTH;

  always_ff @(posedge clk) begin
    payload_valid <= 1'b0;
    payload_first <= 1'b0;
    payload_last <= 1'b0;
    frame_done <= 1'b0;
    if (rst) begin
      index <= '0;
      matched <= 1'b0;
      frame_ok <= 1'b0;
      peer_mac <= '0;
      peer_ip <= '0;
      peer_port <= '0;
    end else begin
      if (byte_valid) begin
        logic [10:0] i;
        i = frame_start ? 11'd0 : index;
        index <= i + 11'd1;
        if (i < 11'd6) dst_mac <= {dst_mac[39:0], byte_data};
        else if (i < 11'd12) src_mac <= {src_mac[39:0], byte_data};
        else if (i < 11'd14) ethertype <= {ethertype[7:0], byte_data};
        else if (i == 11'd14) version_ihl <= byte_data;
        else if (i == 11'd23) protocol <= byte_data;
        else if (i >= 11'd26 && i < 11'd30) src_ip <= {src_ip[23:0], byte_data};
        else if (i >= 11'd30 && i < 11'd34) dst_ip <= {dst_ip[23:0], byte_data};
        else if (i >= 11'd34 && i < 11'd36) src_port <= {src_port[7:0], byte_data};
        else if (i >= 11'd36 && i < 11'd38) dst_port <= {dst_port[7:0], byte_data};
        else if (i >= 11'd38 && i < 11'd40) udp_length <= {udp_length[7:0], byte_data};
        if (i == 11'd42) begin
          matched <= header_match;
          payload_end <= 11'd34 + udp_length[10:0] - 11'd1;
          // Replies may leave before the FCS arrives, so the peer address is
          // taken from the matched header (cut-through), not the CRC verdict.
          if (header_match) begin
            peer_mac <= src_mac;
            peer_ip <= src_ip;
            peer_port <= src_port;
          end
        end
        if (i == 11'd0) matched <= 1'b0;
        if (i >= 11'd42) begin
          logic accept;
          accept = (i == 11'd42)
              ? header_match
              : matched;
          if (accept && (i == 11'd42 || i <= payload_end)) begin
            payload_valid <= 1'b1;
            payload_data <= byte_data;
            payload_first <= i == 11'd42;
            payload_last <= (i == 11'd42) ? (udp_length == 16'd9)
                                          : (i == payload_end);
          end
        end
      end
      if (frame_end && matched) begin
        frame_done <= 1'b1;
        frame_ok <= frame_good;
      end
    end
  end
endmodule
