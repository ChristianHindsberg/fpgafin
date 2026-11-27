# Dense-INT8 deployment bundle

The deployment bundle is the versioned boundary between Python model selection
and the portable C++ implementation. It is independent of scikit-learn,
Python pickles, and any particular FPGA vendor.

The exporter is `src/deployment/bundle.py`; canonical model export and
integer reference code lives in `src/deployment/mlp.py`.

## Fixed v1 contents

Every bundle is one immutable directory containing exactly:

```text
model_manifest.json
quantization.json
weights.bin
golden_inputs.bin
golden_outputs.bin
```

The JSON files use canonical UTF-8 encoding with sorted keys, compact
separators, no NaN values, and one final newline. The manifest binds the other
four files by byte count and SHA-256, then derives a stable bundle identity from
the manifest content without creating a self-hash cycle.

The three binary files begin with the same 48-byte little-endian header:

| Offset | Type | Meaning |
|---:|---|---|
| 0 | `char[8]` | file-specific magic |
| 8 | `uint16` | major version, `1` |
| 10 | `uint16` | minor version, `0` |
| 12 | `uint32` | header size, `48` |
| 16 | `uint32` | endian marker, `0x01020304` |
| 20 | `uint32` | flags, zero in v1 |
| 24 | `uint64` | record or tensor count |
| 32 | `uint64` | scalar element count |
| 40 | `uint64` | payload byte count |

The magics are `FFWGT001`, `FFGIN001`, and `FFGOU001`. Weights are stored in
fixed head/layer/tensor order. Matrices are signed INT8 in input-major,
output-minor order; biases are little-endian signed INT64; requantization
multipliers are signed INT32; shifts are unsigned bytes. Every tensor begins at
an eight-byte boundary and all padding must be zero.

## Numeric contract

The FPGA-facing input is a prequantized, ordered signed-INT8 feature vector.
Input quantization therefore occurs before the bundle replay boundary:

```text
q = saturate_int8(round_ties_away_from_zero(real / input_scale))
```

Each output neuron performs MACs in ascending input order with signed-64
saturation after every addition. Requantization uses a positive signed-32
multiplier, a signed-96 product, a shift from 0 through 62, and nearest rounding
with ties away from zero. Hidden layers apply ReLU after requantization; every
layer then saturates to signed INT8. Both fixed heads have the same dense
topology and one scalar output, ordered as `fill_probability` and
`conditional_markout_bps`.

V1 rejects constant heads, topology differences, extra files, unknown versions,
malformed scales, noncanonical tensor layouts, and hash or golden mismatches.

## INT8 export boundary

`src.deployment.mlp` folds the training scaler into the first affine layer
of each student head. Each layer records INT8 weights, INT64 bias,
calibrated input/weight/output scales, a signed-32 requantization
multiplier, its shift, a signed-96 exact requantization product,
ReLU/identity activation, ties-away rounding, and saturation. The integer
reference performs no floating-point model operations; floats appear only
when converting its final quantized output back into declared output units
for reporting.

The export calibration examples come from the training split. Calibration on
held-out test data would be leakage. The model report measures float-versus-INT8
mean/maximum absolute error on each split and reports analytic MAC, weight-byte,
bias-byte, and requantizer counts. These are architecture counts, not FPGA
placement, timing, power, or DSP estimates. The exporter and the golden vectors
show that serialization and arithmetic agree across implementations; they do
not show that the quantization error is acceptable for a given model.

## Golden coverage

By default, `golden_inputs.bin` contains zero, both signed-INT8 extremes,
alternating extremes, a signed ramp, and positive/negative one-hot extremes for
every feature. The current 50-feature model therefore exports 105 full-model
cases. `golden_outputs.bin` contains the two outputs for each case in fixed head
order. The loader recomputes every output and fails closed on disagreement.

These vectors complement the artificial layer-level saturation, rounding,
signed-96 multiplication, reset, stall, and backpressure RTL tests.

## Export and validation

Export the smoke integration model with explicit provenance:

```bash
python -m src.commands.export_deployment_bundle \
  --artifact results/hardware-search-smoke/selected-student-int8.json \
  --output results/deployment-smoke-bundle \
  --model-version provisional-smoke-v1 \
  --candidate-id compact-16-8-p4 \
  --feature-schema-version m6-v2.1 \
  --dataset-version synthetic-bounded-search-smoke \
  --git-commit "$(git rev-parse HEAD)" \
  --git-dirty
```

Omit `--git-dirty` only for a clean worktree. A successful export validates the
staged directory using the normal loader, syncs it, and atomically renames it
into place. Existing destinations are never updated. Programmatic consumers use
`load_bundle()` or `validate_bundle()` from `src.deployment.bundle`.

The generated smoke bundle is an integration fixture, not a research model. A
research model needs its own source artifact and immutable bundle, with its
actual dataset and split provenance.

## Portable C++ consumer

The portable C++17 loader in `cpp/src/artifact_loader.cpp` parses this exact ABI with
bounded file allocation, verifies file and bundle SHA-256 identities, rejects
unknown schemas and malformed binary/tensor layouts, and matches every golden
output using ordered saturating integer arithmetic. `cpu_reference` prints a
small machine-readable PASS record only after the complete replay succeeds.

PicoJSON 1.3.0 and PicoSHA2 1.0.1 are vendored with their licenses and recorded
checksums under `third_party/`; no network access is needed to compile.

## itch-v1 inputs: fixed input scale

The `itch-v1` features are already signed INT8 when they reach a model: the
board computes them with the shift quantizer in
`src/research/contract_itch.py` (`q = sat_int8(round_ties_away(x / 2**shift))`,
one shift per feature, fitted on training days only). The MLP is therefore
exported with `export_int8_student(..., input_scale=1.0)`, so the bundle's
input quantization is the identity on INT8 values. The arithmetic and the v1
ABI above are unchanged.

## Tree-ensemble bundle (`fpgafin-tree-bundle-v1`)

The weights-in-logic model has its own immutable bundle, written by
`src/deployment/tree.py` and read by `cpp/src/tree_inference.cpp`:

```text
model_manifest.json   files, sizes, SHA-256, identity (as in v1)
model.json            canonical fpgafin-int8-tree-v1 artifact
golden_inputs.bin     same FFGIN001 format and default cases as v1
golden_outputs.bin    same FFGOU001 format, head order as v1
```

Each head is a sum of binary trees over the INT8 input vector:

- an internal node goes left when `x[feature] <= threshold` (an INT8 compare;
  thresholds are in `[-129, 127]`, sklearn's real thresholds floored);
- leaves and the bias are integers in units of `2**-output_shift` output
  LSBs. The loader rejects any head whose `|bias| + sum(max |leaf|)` reaches
  `2**31`, so the sum is exact without saturation;
- the head output is `sat_int8(round_ties_away(sum / 2**output_shift))`.

The MLP and tree bundles share golden inputs, so the CPU references,
`rtl/generated/fpgafin_itch_*.sv`, and the board are all checked on identical
vectors. `cpp/apps/model_benchmark.cpp` validates both bundles before timing
them.
