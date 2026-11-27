"""Byte-perfect Nexys UART echo check. Requires pyserial on the board host."""

import argparse
import hashlib
import json
from pathlib import Path


def samples():
    return [
        bytes([0]),
        bytes([0xA5, 0xFF, 0x00, 0x5A]),
        bytes(range(256)),
        bytes((i * 73 + 19) & 0xFF for i in range(1024)),
    ]


def check_link(port):
    transcript = []
    for payload in samples():
        written = port.write(payload)
        if written != len(payload):
            raise OSError(f"short UART write: {written} of {len(payload)}")
        received = port.read(len(payload))
        if received != payload:
            first = next(
                (i for i, (a, b) in enumerate(zip(payload, received)) if a != b),
                min(len(payload), len(received)),
            )
            raise ValueError(
                f"UART mismatch at byte {first}: sent {len(payload)}, received {len(received)}"
            )
        transcript.append({
            "length": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "sent_hex": payload.hex(),
            "received_hex": received.hex(),
        })
    return transcript


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="serial port, e.g. COM4 or /dev/ttyUSB0")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        import serial
    except ImportError as exc:
        raise SystemExit(
            "Install pyserial on the board host: python -m pip install pyserial"
        ) from exc
    with serial.Serial(args.port, 115200, timeout=3, write_timeout=3) as port:
        transcript = check_link(port)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({
        "schema_version": "nexys-uart-echo-v1",
        "port": args.port,
        "baud": 115200,
        "cases": transcript,
    }, indent=2) + "\n")
    print(f"PASS: {sum(item['length'] for item in transcript)} bytes echoed")


if __name__ == "__main__":
    main()
