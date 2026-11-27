// Builds one Ethernet II / IPv4 / UDP frame around a short payload and feeds
// it to rmii_tx. The IPv4 header checksum is computed when the frame starts;
// the UDP checksum is zero (allowed for IPv4). The payload is read by index
// from the caller's buffer.
module udp_tx #(
    parameter logic [47:0] LOCAL_MAC = 48'h02_00_00_46_50_47,  // locally administered
    parameter logic [31:0] LOCAL_IP = 32'hC0_A8_01_80,
    parameter logic [15:0] LOCAL_PORT = 16'd5001,
    parameter int MAX_PAYLOAD = 64
) (
    input  logic clk,
    input  logic rst,
    input  logic start,
    input  logic [6:0] payload_length,       // 1..MAX_PAYLOAD
    input  logic [47:0] peer_mac,
    input  logic [31:0] peer_ip,
    input  logic [15:0] peer_port,
    output logic [6:0] payload_index,
    input  logic [7:0] payload_byte,
    output logic busy,
    // rmii_tx stream
    output logic mac_start,
    output logic [7:0] mac_data,
    output logic mac_last,
    input  logic mac_ready,
    input  logic mac_busy
);
  localparam logic [15:0] ETHERTYPE_IPV4 = 16'h0800;
  localparam logic [7:0] IPV4_VERSION_IHL = 8'h45;   // IPv4, 5-word header (no options)
  localparam logic [7:0] IP_PROTO_UDP = 8'h11;
  localparam logic [7:0] IP_FLAGS_DF = 8'h40;   // flags/fragment high byte: Don't Fragment
  localparam logic [7:0] IP_TTL = 8'h40;        // time to live: 64
  logic active;
  logic [7:0] index;
  logic [6:0] length;
  logic [47:0] mac;
  logic [31:0] ip;
  logic [15:0] port, ip_total, udp_total, checksum;

  function automatic logic [15:0] ip_checksum(input logic [15:0] total, input logic [31:0] src,
                                               input logic [31:0] dst);
    logic [19:0] sum;
    sum = 20'h4500 + 20'(total) + 20'h4000 + 20'h4011 + 20'(src[31:16]) + 20'(src[15:0])
        + 20'(dst[31:16]) + 20'(dst[15:0]);
    sum = {4'd0, sum[15:0]} + {16'd0, sum[19:16]};
    sum = {4'd0, sum[15:0]} + {16'd0, sum[19:16]};
    return ~sum[15:0];
  endfunction

  function automatic logic [7:0] header_byte(input logic [7:0] i);
    case (i)
      // Ethernet: destination MAC (0..5), source MAC (6..11), ethertype (12..13)
      0: return mac[47:40];  1: return mac[39:32];  2: return mac[31:24];
      3: return mac[23:16];  4: return mac[15:8];   5: return mac[7:0];
      6: return LOCAL_MAC[47:40];  7: return LOCAL_MAC[39:32];  8: return LOCAL_MAC[31:24];
      9: return LOCAL_MAC[23:16];  10: return LOCAL_MAC[15:8];  11: return LOCAL_MAC[7:0];
      12: return ETHERTYPE_IPV4[15:8];  13: return ETHERTYPE_IPV4[7:0];
      // IPv4 header: version/IHL (14), DSCP/ECN (15), total length (16..17)
      14: return IPV4_VERSION_IHL;  15: return 8'h00;
      16: return ip_total[15:8];  17: return ip_total[7:0];
      // identification (18..19), flags/fragment: DF set (20..21), TTL 64 (22), protocol (23)
      18: return 8'h00;  19: return 8'h00;  20: return IP_FLAGS_DF;  21: return 8'h00;
      22: return IP_TTL;  23: return IP_PROTO_UDP;
      // header checksum (24..25), source IP (26..29), destination IP (30..33)
      24: return checksum[15:8];  25: return checksum[7:0];
      26: return LOCAL_IP[31:24];  27: return LOCAL_IP[23:16];
      28: return LOCAL_IP[15:8];   29: return LOCAL_IP[7:0];
      30: return ip[31:24];  31: return ip[23:16];  32: return ip[15:8];  33: return ip[7:0];
      // UDP: source port (34..35), destination port (36..37), length (38..39), checksum (40..41)
      34: return LOCAL_PORT[15:8];  35: return LOCAL_PORT[7:0];
      36: return port[15:8];  37: return port[7:0];
      38: return udp_total[15:8];  39: return udp_total[7:0];
      40: return 8'h00;  41: return 8'h00;
      default: return 8'h00;
    endcase
  endfunction

  assign busy = active || mac_busy;
  assign payload_index = index >= 8'd42 ? 7'(index - 8'd42) : 7'd0;
  // always_comb (not assign) so simulation also re-evaluates when the latched
  // header registers that header_byte reads change.
  always_comb mac_data = index < 8'd42 ? header_byte(index) : payload_byte;
  assign mac_last = index == 8'd41 + {1'b0, length};

  always_ff @(posedge clk) begin
    mac_start <= 1'b0;
    if (rst) begin
      active <= 1'b0;
      index <= '0;
    end else if (!active) begin
      if (start && !mac_busy) begin
        active <= 1'b1;
        index <= '0;
        length <= payload_length;
        mac <= peer_mac;
        ip <= peer_ip;
        port <= peer_port;
        ip_total <= 16'd28 + {9'd0, payload_length};
        udp_total <= 16'd8 + {9'd0, payload_length};
        checksum <= ip_checksum(16'd28 + {9'd0, payload_length}, LOCAL_IP, peer_ip);
      end
    end else begin
      if (index == 8'd0 && !mac_busy) mac_start <= 1'b1;
      if (mac_ready) begin
        if (mac_last) active <= 1'b0;
        else index <= index + 8'd1;
      end
    end
  end
endmodule
