"""Nasdaq TotalView-ITCH 5.0 decoding into integer event arrays.

The sample files are a sequence of messages, each prefixed by a two-byte
big-endian length. Every message starts with a one-byte type, a two-byte stock
locate, a two-byte tracking number, and a six-byte nanoseconds-since-midnight
timestamp. Prices are ``price(4)`` integers (1 unit = $0.0001) and sizes are
shares; nothing here converts to floating point.

The scanner is a Numba kernel over an in-memory byte buffer so a full day can
be streamed from gzip in fixed-size chunks. File I/O lives in
``src.commands.itch_extract``; this module accepts and returns plain values.
"""

import struct

import numba
import numpy as np

# Message types kept in the normalized event arrays.
SYSTEM_EVENT = ord("S")
STOCK_DIRECTORY = ord("R")
TRADING_ACTION = ord("H")
ADD = ord("A")
ADD_ATTRIBUTED = ord("F")
EXECUTED = ord("E")
EXECUTED_WITH_PRICE = ord("C")
CANCEL = ord("X")
DELETE = ord("D")
REPLACE = ord("U")
TRADE = ord("P")
CROSS_TRADE = ord("Q")
BROKEN_TRADE = ord("B")

ORDER_KINDS = (ADD, ADD_ATTRIBUTED, EXECUTED, EXECUTED_WITH_PRICE, CANCEL, DELETE,
               REPLACE, TRADE, CROSS_TRADE, BROKEN_TRADE)
GLOBAL_KINDS = (SYSTEM_EVENT, STOCK_DIRECTORY)
SYMBOL_KINDS = (TRADING_ACTION,) + ORDER_KINDS

# Declared ITCH 5.0 message lengths, used to reject malformed input.
MESSAGE_LENGTHS = {
    "S": 12, "R": 39, "H": 25, "Y": 20, "L": 26, "V": 35, "W": 12, "K": 28,
    "J": 35, "h": 21, "A": 36, "F": 40, "E": 31, "C": 36, "X": 23, "D": 19,
    "U": 35, "P": 44, "Q": 40, "B": 19, "I": 50, "N": 20, "O": 48,
}

EVENT_FIELDS = ("timestamp_ns", "locate", "kind", "side", "ref", "new_ref",
                "shares", "price", "match", "aux", "stock")

_LENGTH_TABLE = np.zeros(256, dtype=np.int64)
for _name, _length in MESSAGE_LENGTHS.items():
    _LENGTH_TABLE[ord(_name)] = _length


def stock_code(symbol):
    """Pack an ITCH right-padded eight-byte symbol into a signed integer."""
    raw = symbol.encode("ascii").ljust(8, b" ")
    if len(raw) != 8:
        raise ValueError("ITCH symbols are at most eight ASCII characters")
    return int.from_bytes(raw, "big", signed=True)


def stock_name(code):
    """Unpack :func:`stock_code`."""
    return int(code).to_bytes(8, "big", signed=True).decode("ascii").rstrip()


@numba.njit(cache=True, inline="always")
def _u16(buf, at):
    return (np.int64(buf[at]) << 8) | np.int64(buf[at + 1])


@numba.njit(cache=True, inline="always")
def _u32(buf, at):
    return (_u16(buf, at) << 16) | _u16(buf, at + 2)


@numba.njit(cache=True, inline="always")
def _u48(buf, at):
    return (_u16(buf, at) << 32) | _u32(buf, at + 2)


@numba.njit(cache=True, inline="always")
def _i64(buf, at):
    value = np.int64(0)
    for offset in range(8):
        value = (value << 8) | np.int64(buf[at + offset])
    return value


@numba.njit(cache=True)
def _scan(buf, start, end, keep_kind, keep_locate, global_kind, lengths, out, count):
    """Decode kept messages from ``buf[start:end]`` into ``out`` rows.

    Returns ``(next_position, count, error)``. Scanning stops before a
    message that is incomplete in this buffer or when ``out`` is full; the
    caller refills or flushes and resumes at ``next_position``. ``error`` is
    zero, or the buffer offset of a message whose declared length does not
    match the ITCH 5.0 length for its type.
    """
    capacity = out.shape[0]
    position = start
    while position + 2 <= end:
        length = _u16(buf, position)
        body = position + 2
        if body + length > end:
            break
        kind = np.int64(buf[body])
        expected = lengths[kind]
        if expected != 0 and expected != length:
            return position, count, position + 1
        locate = _u16(buf, body + 1)
        keep = global_kind[kind] or (keep_kind[kind] and keep_locate[locate])
        if keep:
            if count == capacity:
                break
            row = out[count]
            for field in range(row.shape[0]):
                row[field] = 0
            row[0] = _u48(buf, body + 5)
            row[1] = locate
            row[2] = kind
            if kind == 83:  # S
                row[9] = buf[body + 11]
            elif kind == 82:  # R
                row[10] = _i64(buf, body + 11)
                row[9] = buf[body + 19]
                row[6] = _u32(buf, body + 21)
            elif kind == 72:  # H
                row[10] = _i64(buf, body + 11)
                row[9] = buf[body + 19]
            elif kind == 65 or kind == 70:  # A, F
                row[4] = _i64(buf, body + 11)
                row[3] = 1 if buf[body + 19] == 66 else -1
                row[6] = _u32(buf, body + 20)
                row[10] = _i64(buf, body + 24)
                row[7] = _u32(buf, body + 32)
            elif kind == 69:  # E
                row[4] = _i64(buf, body + 11)
                row[6] = _u32(buf, body + 19)
                row[8] = _i64(buf, body + 23)
            elif kind == 67:  # C
                row[4] = _i64(buf, body + 11)
                row[6] = _u32(buf, body + 19)
                row[8] = _i64(buf, body + 23)
                row[9] = buf[body + 31]
                row[7] = _u32(buf, body + 32)
            elif kind == 88:  # X
                row[4] = _i64(buf, body + 11)
                row[6] = _u32(buf, body + 19)
            elif kind == 68:  # D
                row[4] = _i64(buf, body + 11)
            elif kind == 85:  # U
                row[4] = _i64(buf, body + 11)
                row[5] = _i64(buf, body + 19)
                row[6] = _u32(buf, body + 27)
                row[7] = _u32(buf, body + 31)
            elif kind == 80:  # P
                row[4] = _i64(buf, body + 11)
                row[3] = 1 if buf[body + 19] == 66 else -1
                row[6] = _u32(buf, body + 20)
                row[10] = _i64(buf, body + 24)
                row[7] = _u32(buf, body + 32)
                row[8] = _i64(buf, body + 36)
            elif kind == 81:  # Q
                row[6] = _i64(buf, body + 11)
                row[10] = _i64(buf, body + 19)
                row[7] = _u32(buf, body + 27)
                row[8] = _i64(buf, body + 31)
                row[9] = buf[body + 39]
            elif kind == 66:  # B
                row[8] = _i64(buf, body + 11)
            count += 1
        position = body + length
    return position, count, 0


@numba.njit(cache=True)
def _activity(buf, start, end, lengths, counts):
    """Accumulate per-locate activity: adds, executions, executed shares, trades."""
    position = start
    while position + 2 <= end:
        length = _u16(buf, position)
        body = position + 2
        if body + length > end:
            break
        kind = np.int64(buf[body])
        expected = lengths[kind]
        if expected != 0 and expected != length:
            return position, position + 1
        locate = _u16(buf, body + 1)
        if kind == 65 or kind == 70:
            counts[locate, 0] += 1
            counts[locate, 7] = _u32(buf, body + 32)
        elif kind == 69 or kind == 67:
            counts[locate, 1] += 1
            counts[locate, 2] += _u32(buf, body + 19)
        elif kind == 80:
            counts[locate, 3] += 1
        elif kind == 88 or kind == 68:
            counts[locate, 4] += 1
        elif kind == 82:
            counts[locate, 5] = _i64(buf, body + 11)
            counts[locate, 6] = _u32(buf, body + 21)
        position = body + length
    return position, 0


class ItchScanner:
    """Incrementally decode chunks of an ITCH byte stream.

    ``feed`` accepts arbitrary chunk boundaries and returns decoded rows as an
    ``(n, len(EVENT_FIELDS))`` int64 array. Only system events, the stock
    directory, and per-symbol messages for ``locates`` (or every locate when
    ``locates`` is ``None``) are kept.
    """

    def __init__(self, locates=None, capacity=1 << 20):
        self._keep_kind = np.zeros(256, dtype=np.bool_)
        for kind in SYMBOL_KINDS:
            self._keep_kind[kind] = True
        self._global = np.zeros(256, dtype=np.bool_)
        for kind in GLOBAL_KINDS:
            self._global[kind] = True
        self._locates = np.zeros(65536, dtype=np.bool_)
        if locates is None:
            self._locates[:] = True
        else:
            for locate in locates:
                self._locates[int(locate)] = True
        self._out = np.zeros((capacity, len(EVENT_FIELDS)), dtype=np.int64)
        self._pending = b""
        self.bytes_consumed = 0

    def feed(self, chunk):
        data = self._pending + bytes(chunk)
        buf = np.frombuffer(data, dtype=np.uint8)
        position, parts = 0, []
        while True:
            position, count, error = _scan(buf, position, len(buf), self._keep_kind,
                                           self._locates, self._global, _LENGTH_TABLE,
                                           self._out, 0)
            if error:
                raise ValueError(
                    f"malformed ITCH message at stream offset "
                    f"{self.bytes_consumed + error - 1}")
            parts.append(self._out[:count].copy())
            if count < self._out.shape[0]:
                break
        self._pending = data[position:]
        self.bytes_consumed += position
        return np.concatenate(parts) if parts else self._out[:0].copy()

    def finish(self):
        """Fail if the stream ended inside a message."""
        if self._pending:
            raise ValueError(f"ITCH stream ends with {len(self._pending)} trailing bytes")


class ActivityCounter:
    """Per-locate message counts used to choose a symbol universe."""

    COLUMNS = ("adds", "executions", "executed_shares", "hidden_trades", "cancels",
               "stock", "round_lot", "last_add_price")

    def __init__(self):
        self.counts = np.zeros((65536, len(self.COLUMNS)), dtype=np.int64)
        self._pending = b""
        self.bytes_consumed = 0

    def feed(self, chunk):
        data = self._pending + bytes(chunk)
        buf = np.frombuffer(data, dtype=np.uint8)
        position, error = _activity(buf, 0, len(buf), _LENGTH_TABLE, self.counts)
        if error:
            raise ValueError(f"malformed ITCH message at stream offset "
                             f"{self.bytes_consumed + error - 1}")
        self._pending = data[position:]
        self.bytes_consumed += position

    def finish(self):
        if self._pending:
            raise ValueError(f"ITCH stream ends with {len(self._pending)} trailing bytes")


def events_as_columns(rows):
    """Return a ``{field: int64 array}`` view of decoded rows."""
    rows = np.asarray(rows, dtype=np.int64).reshape(-1, len(EVENT_FIELDS))
    return {name: np.ascontiguousarray(rows[:, index])
            for index, name in enumerate(EVENT_FIELDS)}


# --- Encoding, for fixtures and RTL stimulus -------------------------------------

def _header(kind, locate, timestamp_ns, tracking=0):
    if not 0 <= timestamp_ns < (1 << 48):
        raise ValueError("ITCH timestamps are 48-bit nanoseconds")
    return (kind.encode("ascii") + struct.pack(">HH", locate, tracking)
            + timestamp_ns.to_bytes(6, "big"))


def _symbol(symbol):
    return symbol.encode("ascii").ljust(8, b" ")


def encode_message(kind, *, locate=0, timestamp_ns=0, **fields):
    """Encode one ITCH 5.0 message body (without the length prefix)."""
    head = _header(kind, locate, timestamp_ns)
    side = lambda value: b"B" if value in ("B", "buy", 1) else b"S"  # noqa: E731
    if kind == "S":
        body = fields.get("event", "Q").encode("ascii")
    elif kind == "R":
        body = (_symbol(fields["symbol"]) + fields.get("category", "Q").encode("ascii")
                + b"N" + struct.pack(">I", fields.get("round_lot", 100))
                + b"N" + b"C" + b"Z " + b"P" + b"N" + b" " + b"1" + b"N"
                + struct.pack(">I", 0) + b"N")
    elif kind == "H":
        body = (_symbol(fields["symbol"]) + fields.get("state", "T").encode("ascii")
                + b"\x00" + b"    ")
    elif kind in ("A", "F"):
        body = (struct.pack(">Q", fields["ref"]) + side(fields["side"])
                + struct.pack(">I", fields["shares"]) + _symbol(fields["symbol"])
                + struct.pack(">I", fields["price"]))
        if kind == "F":
            body += fields.get("mpid", "TEST").encode("ascii")
    elif kind == "E":
        body = struct.pack(">QIQ", fields["ref"], fields["shares"], fields.get("match", 0))
    elif kind == "C":
        body = (struct.pack(">QIQ", fields["ref"], fields["shares"], fields.get("match", 0))
                + fields.get("printable", "Y").encode("ascii")
                + struct.pack(">I", fields["price"]))
    elif kind == "X":
        body = struct.pack(">QI", fields["ref"], fields["shares"])
    elif kind == "D":
        body = struct.pack(">Q", fields["ref"])
    elif kind == "U":
        body = struct.pack(">QQII", fields["ref"], fields["new_ref"], fields["shares"],
                           fields["price"])
    elif kind == "P":
        body = (struct.pack(">Q", fields.get("ref", 0)) + side(fields["side"])
                + struct.pack(">I", fields["shares"]) + _symbol(fields["symbol"])
                + struct.pack(">IQ", fields["price"], fields.get("match", 0)))
    elif kind == "Q":
        body = (struct.pack(">Q", fields["shares"]) + _symbol(fields["symbol"])
                + struct.pack(">IQ", fields["price"], fields.get("match", 0))
                + fields.get("cross", "O").encode("ascii"))
    elif kind == "B":
        body = struct.pack(">Q", fields["match"])
    else:
        raise ValueError(f"encoder does not support ITCH type {kind!r}")
    message = head + body
    if len(message) != MESSAGE_LENGTHS[kind]:
        raise AssertionError(f"encoded {kind} has length {len(message)}")
    return message


def frame(messages):
    """Prefix each message body with its two-byte big-endian length."""
    return b"".join(struct.pack(">H", len(message)) + message for message in messages)
