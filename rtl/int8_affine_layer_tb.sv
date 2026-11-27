module int8_affine_layer_tb;
  logic clk = 0, rst = 1;
  always #5 clk = ~clk;

  logic tie_in_valid = 0, tie_in_ready, tie_out_valid, tie_out_ready = 1;
  logic [63:0] tie_in_timestamp = 0, tie_out_timestamp;
  logic signed [7:0] tie_in_features = 0, tie_out_features;
  int8_affine_layer #(
    .WEIGHTS_PACKED(8'sd1), .BIASES_PACKED(64'sd0),
    .REQUANT_MULTIPLIER(32'sd1), .REQUANT_SHIFT(1)
  ) tie_dut (
    .clk, .rst, .in_valid(tie_in_valid), .in_ready(tie_in_ready),
    .in_timestamp(tie_in_timestamp), .in_features(tie_in_features),
    .out_valid(tie_out_valid), .out_ready(tie_out_ready),
    .out_timestamp(tie_out_timestamp), .out_features(tie_out_features)
  );

  logic sat_in_valid = 0, sat_in_ready, sat_out_valid, sat_out_ready = 1;
  logic [63:0] sat_in_timestamp = 0, sat_out_timestamp;
  logic signed [7:0] sat_in_features = 0, sat_out_features;
  int8_affine_layer #(
    .WEIGHTS_PACKED(8'sd127),
    .BIASES_PACKED(64'sh7fff_ffff_ffff_fffe),
    .REQUANT_MULTIPLIER(32'sd1), .REQUANT_SHIFT(62)
  ) positive_sat_dut (
    .clk, .rst, .in_valid(sat_in_valid), .in_ready(sat_in_ready),
    .in_timestamp(sat_in_timestamp), .in_features(sat_in_features),
    .out_valid(sat_out_valid), .out_ready(sat_out_ready),
    .out_timestamp(sat_out_timestamp), .out_features(sat_out_features)
  );

  logic neg_in_valid = 0, neg_in_ready, neg_out_valid, neg_out_ready = 1;
  logic [63:0] neg_in_timestamp = 0, neg_out_timestamp;
  logic signed [7:0] neg_in_features = 0, neg_out_features;
  int8_affine_layer #(
    .WEIGHTS_PACKED(8'sd127),
    .BIASES_PACKED(64'sh8000_0000_0000_0001),
    .REQUANT_MULTIPLIER(32'sd1), .REQUANT_SHIFT(62)
  ) negative_sat_dut (
    .clk, .rst, .in_valid(neg_in_valid), .in_ready(neg_in_ready),
    .in_timestamp(neg_in_timestamp), .in_features(neg_in_features),
    .out_valid(neg_out_valid), .out_ready(neg_out_ready),
    .out_timestamp(neg_out_timestamp), .out_features(neg_out_features)
  );

  logic packed_in_valid = 0, packed_in_ready, packed_out_valid;
  logic packed_out_ready = 1;
  logic [63:0] packed_in_timestamp = 0, packed_out_timestamp;
  logic signed [15:0] packed_in_features = 0, packed_out_features;
  int8_affine_layer #(
    .INPUTS(2), .OUTPUTS(2),
    .WEIGHTS_PACKED({8'sd5, 8'sd4, -8'sd3, 8'sd2}),
    .BIASES_PACKED({-64'sd1, 64'sd1})
  ) packed_dut (
    .clk, .rst, .in_valid(packed_in_valid), .in_ready(packed_in_ready),
    .in_timestamp(packed_in_timestamp), .in_features(packed_in_features),
    .out_valid(packed_out_valid), .out_ready(packed_out_ready),
    .out_timestamp(packed_out_timestamp), .out_features(packed_out_features)
  );

  logic relu_in_valid = 0, relu_in_ready, relu_out_valid, relu_out_ready = 1;
  logic [63:0] relu_in_timestamp = 0, relu_out_timestamp;
  logic signed [7:0] relu_in_features = 0, relu_out_features;
  int8_affine_layer #(.WEIGHTS_PACKED(8'sd1), .RELU(1'b1)) relu_dut (
    .clk, .rst, .in_valid(relu_in_valid), .in_ready(relu_in_ready),
    .in_timestamp(relu_in_timestamp), .in_features(relu_in_features),
    .out_valid(relu_out_valid), .out_ready(relu_out_ready),
    .out_timestamp(relu_out_timestamp), .out_features(relu_out_features)
  );

  // The extreme bias and maximum legal multiplier force a product wider than
  // 64 bits. Output zero is positive and occupies the low byte.
  logic wide_in_valid = 0, wide_in_ready, wide_out_valid, wide_out_ready = 1;
  logic [63:0] wide_in_timestamp = 0, wide_out_timestamp;
  logic signed [7:0] wide_in_features = 0;
  logic signed [15:0] wide_out_features;
  int8_affine_layer #(
    .INPUTS(1), .OUTPUTS(2), .WEIGHTS_PACKED(16'sd0),
    .BIASES_PACKED({64'sh8000_0000_0000_0000,
                    64'sh7fff_ffff_ffff_ffff}),
    .REQUANT_MULTIPLIER(32'sh7fff_ffff), .REQUANT_SHIFT(62)
  ) wide_dut (
    .clk, .rst, .in_valid(wide_in_valid), .in_ready(wide_in_ready),
    .in_timestamp(wide_in_timestamp), .in_features(wide_in_features),
    .out_valid(wide_out_valid), .out_ready(wide_out_ready),
    .out_timestamp(wide_out_timestamp), .out_features(wide_out_features)
  );

  logic ordered_in_valid = 0, ordered_in_ready, ordered_out_valid;
  logic ordered_out_ready = 1;
  logic [63:0] ordered_in_timestamp = 0, ordered_out_timestamp;
  logic signed [15:0] ordered_in_features;
  logic signed [7:0] ordered_out_features;
  int8_affine_layer #(
    .INPUTS(2), .OUTPUTS(1),
    .WEIGHTS_PACKED({8'sd127, 8'sd127}),
    .BIASES_PACKED(64'h7fff_ffff_ffff_fff5),
    .REQUANT_MULTIPLIER(32'sd1), .REQUANT_SHIFT(62)
  ) ordered_dut (
    .clk, .rst, .in_valid(ordered_in_valid), .in_ready(ordered_in_ready),
    .in_timestamp(ordered_in_timestamp), .in_features(ordered_in_features),
    .out_valid(ordered_out_valid), .out_ready(ordered_out_ready),
    .out_timestamp(ordered_out_timestamp), .out_features(ordered_out_features)
  );

  task automatic tie_send(input logic signed [7:0] value,
                          input logic signed [7:0] expected,
                          input logic [63:0] stamp);
    begin
      @(negedge clk); while (!tie_in_ready) @(negedge clk);
      tie_in_valid = 1; tie_in_features = value; tie_in_timestamp = stamp;
      @(negedge clk); tie_in_valid = 0;
      while (!tie_out_valid) @(negedge clk);
      if (tie_out_features !== expected || tie_out_timestamp !== stamp)
        $fatal(1, "tie vector mismatch got=%0d", tie_out_features);
    end
  endtask

  initial begin
    repeat (2) @(posedge clk);
    rst = 0;

    tie_send(8'sd1, 8'sd1, 64'd1);
    tie_send(-8'sd1, -8'sd1, 64'd2);

    @(negedge clk); sat_in_valid = 1; sat_in_features = 8'sd127;
    sat_in_timestamp = 64'd3;
    @(negedge clk); sat_in_valid = 0;
    while (!sat_out_valid) @(negedge clk);
    if (sat_out_features !== 8'sd2) $fatal(1, "positive accumulator saturation");

    @(negedge clk); neg_in_valid = 1; neg_in_features = -8'sd128;
    neg_in_timestamp = 64'd4;
    @(negedge clk); neg_in_valid = 0;
    while (!neg_out_valid) @(negedge clk);
    if (neg_out_features !== -8'sd2) $fatal(1, "negative accumulator saturation");

    @(negedge clk); relu_in_valid = 1; relu_in_features = -8'sd5;
    @(negedge clk); relu_in_valid = 0;
    while (!relu_out_valid) @(negedge clk);
    if (relu_out_features !== 8'sd0) $fatal(1, "ReLU mismatch");

    @(negedge clk); wide_in_valid = 1; wide_in_timestamp = 64'd8;
    wide_in_features = 0;
    @(negedge clk); wide_in_valid = 0;
    while (!wide_out_valid) @(negedge clk);
    if (wide_out_timestamp !== 64'd8 ||
        wide_out_features !== {-8'sd128, 8'sd127})
      $fatal(1, "signed 96-bit product mismatch %h", wide_out_features);

    // The first MAC saturates high; the second then subtracts 16129. Checking
    // the final internal accumulator makes ordered, stepwise saturation
    // observable even though both alternatives clip to the same INT8 result.
    @(negedge clk); ordered_in_valid = 1; ordered_in_timestamp = 64'd9;
    ordered_in_features = {-8'sd127, 8'sd127};
    @(negedge clk); ordered_in_valid = 0;
    wait (ordered_dut.state == ordered_dut.REQUANT);
    #1;
    if (ordered_dut.accumulator !== 64'sh7fff_ffff_ffff_c0fe)
      $fatal(1, "ordered stepwise accumulator mismatch %h",
             ordered_dut.accumulator);
    while (!ordered_out_valid) @(negedge clk);
    if (ordered_out_features !== 8'sd2)
      $fatal(1, "ordered stepwise output mismatch");

    // Packed ordering and independent output biases match the Python vector.
    @(negedge clk); packed_in_valid = 1; packed_in_timestamp = 64'd10;
    packed_in_features = {-8'sd2, 8'sd3};
    @(negedge clk); packed_in_valid = 0;
    while (!packed_out_valid) @(negedge clk);
    if (packed_out_features !== {-8'sd20, -8'sd1})
      $fatal(1, "packed vector mismatch %h", packed_out_features);

    // A stalled result holds all payload bits and blocks a replacement.
    packed_out_ready = 0;
    repeat (3) begin
      @(negedge clk);
      if (!packed_out_valid || packed_in_ready || packed_out_timestamp !== 64'd10 ||
          packed_out_features !== {-8'sd20, -8'sd1})
        $fatal(1, "stalled result changed");
    end

    // Consume the result and accept the next burst element on the same edge.
    packed_out_ready = 1; packed_in_valid = 1; packed_in_timestamp = 64'd11;
    packed_in_features = {8'sd0, 8'sd1};
    @(negedge clk); packed_in_valid = 0;
    while (!packed_out_valid) @(negedge clk);
    if (packed_out_timestamp !== 64'd11 ||
        packed_out_features !== {-8'sd4, 8'sd3})
      $fatal(1, "burst replacement mismatch");

    // Reset drops a pending result and clears output payloads.
    packed_out_ready = 0;
    rst = 1;
    @(posedge clk); #1;
    if (packed_out_valid || packed_out_timestamp !== 0 || packed_out_features !== 0)
      $fatal(1, "reset mismatch");
    rst = 0;

    $display("INT8_AFFINE_PASS");
    $finish;
  end
endmodule
