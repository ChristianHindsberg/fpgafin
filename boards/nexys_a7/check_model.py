"""Replay every smoke bundle vector through the Nexys model UART packet ABI."""

import argparse
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "artifacts" / "fpgafin-smoke-bundle"


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for value in data:
        crc ^= value << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
    return crc


def frame(opcode: int, sequence: int, payload: bytes = b"") -> bytes:
    if not 0 <= len(payload) <= 64:
        raise ValueError("packet payload exceeds 64 bytes")
    body = struct.pack("<BBHH", 1, opcode, sequence, len(payload)) + payload
    return b"\xA5\x5A" + body + struct.pack("<H", crc16(body))


def read_exact(port, length: int) -> bytes:
    chunks = []
    remaining = length
    while remaining:
        chunk = port.read(remaining)
        if not chunk:
            raise TimeoutError(f"UART timeout: {remaining} of {length} bytes missing")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def exchange(port, opcode: int, sequence: int, payload: bytes = b""):
    request = frame(opcode, sequence, payload)
    if port.write(request) != len(request):
        raise OSError("short UART write")
    header = read_exact(port, 8)
    if header[:2] != b"\xA5\x5A":
        raise ValueError("response sync mismatch")
    version, result_type, result_seq, length = struct.unpack("<BBHH", header[2:])
    if version != 1 or result_seq != sequence or length > 64:
        raise ValueError("response version, sequence, or length mismatch")
    tail = read_exact(port, length + 2)
    if struct.unpack("<H", tail[-2:])[0] != crc16(header[2:] + tail[:-2]):
        raise ValueError("response CRC mismatch")
    if result_type == 0xE0:
        raise ValueError(f"board protocol error {tail[:-2].hex()}")
    if result_type != (opcode | 0x80):
        raise ValueError("response type mismatch")
    return tail[:-2], request, header + tail


def golden_vectors(bundle: Path):
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    try:
        from src.deployment.bundle import validate_bundle
    except ModuleNotFoundError as exc:
        raise SystemExit(
            "Bundle validation needs numpy on the board host: "
            "python -m pip install pyserial numpy"
        ) from exc
    validate_bundle(bundle)
    manifest = json.loads((bundle / "model_manifest.json").read_text())
    inputs = (bundle / "golden_inputs.bin").read_bytes()
    outputs = (bundle / "golden_outputs.bin").read_bytes()
    count = struct.unpack_from("<Q", inputs, 24)[0]
    if count != 105 or struct.unpack_from("<Q", outputs, 24)[0] != count:
        raise ValueError("unexpected smoke bundle vector count")
    rows = [inputs[48 + i*50:48 + (i+1)*50] for i in range(count)]
    answers = [outputs[48 + i*2:48 + (i+1)*2] for i in range(count)]
    return manifest["bundle_sha256"], list(zip(rows, answers))


def check_model(port, bundle: Path = BUNDLE):
    bundle_sha, vectors = golden_vectors(bundle)
    identity, _, _ = exchange(port, 3, 0)
    if identity.hex() != bundle_sha:
        raise ValueError("board bundle SHA-256 does not match selected bundle")
    transcript = []
    for index, (features, expected) in enumerate(vectors, 1):
        timestamp = index.to_bytes(8, "little")
        result, request, response = exchange(port, 2, index, timestamp + features)
        if len(result) != 14 or result[:8] != timestamp or result[8:10] != expected:
            raise ValueError(f"model mismatch at golden case {index - 1}")
        cycles = int.from_bytes(result[10:14], "little")
        if cycles != 1738:
            raise ValueError(
                f"unexpected core cycles at golden case {index - 1}: {cycles}"
            )
        transcript.append({
            "case": index - 1,
            "request_hex": request.hex(),
            "response_hex": response.hex(),
            "cycles": cycles,
        })
    return {"bundle_sha256": bundle_sha, "exact_matches": len(transcript),
            "cases": transcript}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        import serial
    except ImportError as exc:
        raise SystemExit(
            "Install pyserial on the board host: python -m pip install pyserial numpy"
        ) from exc
    with serial.Serial(args.port, 115200, timeout=3, write_timeout=3) as port:
        result = check_model(port)
    result.update({"schema_version": "nexys-model-replay-v1", "port": args.port,
                   "baud": 115200, "evidence_label": "provisional-smoke-hardware"})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(f"PASS: {result['exact_matches']} model cases, bundle {result['bundle_sha256']}")


if __name__ == "__main__":
    main()
