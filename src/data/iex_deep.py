"""IEX DEEP+ (``DPLS``, specification v1.06) as itch-v1 event arrays (T59).

IEX HIST publishes DEEP+ as a gzipped pcapng capture of the IEX-TP multicast
feed. :class:`DeepPlusScanner` walks the pcapng blocks, the Ethernet, IPv4 and
UDP headers and the IEX-TP segments, and keeps the messages of the requested
symbols (plus the System Events) as raw integer rows. :class:`DeepPlusConverter`
then translates one symbol's rows into the event columns that
:func:`src.data.itch.events_as_columns` returns, so the ITCH book replay and
the itch-v1 dataset builder run unchanged:

* Add Order ``a`` -> ADD.
* Order Modify ``M`` with the priority bit 0 (reset) -> REPLACE to a new
  reference number (the order goes to the back of its new level).
* ``M`` with priority kept at the same price and a smaller size -> CANCEL of
  the difference (keeps its place). Any other kept-priority modify (a price
  change, or a size that does not fall) is counted as an anomaly and becomes
  a REPLACE.
* Order Delete ``R`` -> DELETE.
* Order Executed ``L`` -> EXECUTED, or EXECUTED_WITH_PRICE when the trade
  price differs from the resting order's price (price improvement or price
  sliding, which the specification allows).
* Trade ``T`` (non-displayed against non-displayed, no resting displayed
  order) -> TRADE with side 0, counted separately.
* Trade Break ``B`` -> BROKEN_TRADE.
* Clear Book ``C`` -> DELETE of every resting order of the symbol.
* System Event ``S`` -> SYSTEM_EVENT with the ITCH codes (``R`` start of
  regular market hours becomes ``Q``); Trading Status ``H`` -> TRADING_ACTION
  (order acceptance ``O`` becomes ITCH quotation-only ``Q``).

Units match ITCH: prices are price(4) (DEEP+ prices carry 4 implied
decimals), sizes are shares, and times are nanoseconds since midnight US
Eastern of the trading day (DEEP+ stamps nanoseconds since the epoch, UTC).
Only displayed orders are in DEEP+, so queue position among displayed orders
is exact but non-displayed interest is invisible until it trades.

Plain values in and out; file I/O lives in ``src.commands.iex_extract``.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

import numba
import numpy as np

from .itch import (
    ADD,
    BROKEN_TRADE,
    CANCEL,
    DELETE,
    EVENT_FIELDS,
    EXECUTED,
    EXECUTED_WITH_PRICE,
    REPLACE,
    SYSTEM_EVENT,
    TRADE,
    TRADING_ACTION,
    stock_code,
)

IEX_TP_PROTOCOL = 0x8005
IEX_TP_HEADER = 40
NS_PER_HOUR = 3_600_000_000_000
NS_PER_DAY = 24 * NS_PER_HOUR

# Raw row columns written by the scanner (one row per kept message).
RAW_FIELDS = ("epoch_ns", "symbol", "type", "flag", "order_id", "size", "price",
              "trade_id", "capture_ns")
SCAN_COUNTERS = ("blocks", "packets", "non_ipv4_udp", "foreign_protocol", "segments",
                 "messages", "kept", "sequence_gaps", "gap_messages", "truncated_segments",
                 "duplicate_segments")
QUALITY_FIELDS = ("messages", "adds", "modify_reset", "modify_kept_decrease",
                  "modify_kept_other", "deletes", "executions", "executions_price_differs",
                  "nondisplayed_trades", "trade_breaks", "clear_book", "clear_book_deleted",
                  "unknown_reference", "duplicate_add", "overfill", "modify_noop",
                  "trading_status", "system_events", "ignored_types")

_SYSTEM_EVENTS = {ord("O"): ord("O"), ord("S"): ord("S"), ord("R"): ord("Q"),
                  ord("M"): ord("M"), ord("E"): ord("E"), ord("C"): ord("C")}
_TRADING_STATUS = {ord("H"): ord("H"), ord("O"): ord("Q"), ord("P"): ord("P"),
                   ord("T"): ord("T")}
_SIDES = {ord("8"): 1, ord("5"): -1}


def _first_sunday(year, month):
    day = date(year, month, 1)
    return day + timedelta(days=(6 - day.weekday()) % 7)


def eastern_midnight_epoch_ns(day):
    """UTC epoch nanoseconds of 00:00 US Eastern on ``day`` (a ``date`` or ISO string).

    US daylight time runs from 02:00 on the second Sunday of March to 02:00 on
    the first Sunday of November (rule since 2007). Midnight falls before the
    02:00 switch, so it is daylight time exactly when the second Sunday of
    March < ``day`` <= the first Sunday of November.
    """
    if isinstance(day, str):
        day = date.fromisoformat(day)
    start = _first_sunday(day.year, 3) + timedelta(days=7)
    end = _first_sunday(day.year, 11)
    offset_hours = 4 if start < day <= end else 5
    epoch = (day - date(1970, 1, 1)).days * NS_PER_DAY
    return epoch + offset_hours * NS_PER_HOUR


@numba.njit(cache=True, inline="always")
def _le(buf, at, width):
    value = np.int64(0)
    for offset in range(width - 1, -1, -1):
        value = (value << 8) | np.int64(buf[at + offset])
    return value


@numba.njit(cache=True, inline="always")
def _be8(buf, at):
    value = np.int64(0)
    for offset in range(8):
        value = (value << 8) | np.int64(buf[at + offset])
    return value


@numba.njit(cache=True)
def _segment(buf, at, end, capture, keep, out, count, counters, state):
    """Decode one IEX-TP segment at ``buf[at:end]``; returns the new row count."""
    if end - at < IEX_TP_HEADER:
        counters[9] += 1
        return count
    if _le(buf, at + 2, 2) != IEX_TP_PROTOCOL:
        counters[3] += 1
        return count
    counters[4] += 1
    payload = _le(buf, at + 12, 2)
    messages = _le(buf, at + 14, 2)
    first = _le(buf, at + 24, 8)
    if messages > 0 and state[0] != 0 and first + messages <= state[0]:
        counters[10] += 1                    # a replayed segment: already decoded
        return count
    if messages > 0:
        if state[0] != 0 and first != state[0]:
            counters[7] += 1
            if first > state[0]:
                counters[8] += first - state[0]
        if first + messages > state[0]:
            state[0] = first + messages
    position = at + IEX_TP_HEADER
    stop = min(end, position + payload)
    while position + 2 <= stop:
        length = _le(buf, position, 2)
        body = position + 2
        if body + length > stop or length < 1:
            counters[9] += 1
            break
        counters[5] += 1
        kind = np.int64(buf[body])
        symbol = np.int64(0)
        if kind != 83 and length >= 18:      # every kept type but S has the symbol at 10
            symbol = _be8(buf, body + 10)
        kept = kind == 83 and length >= 10
        if not kept and length >= 18:
            for code in keep:
                if code == symbol:
                    kept = True
                    break
        if kept:
            row = out[count]
            for column in range(row.shape[0]):
                row[column] = 0
            row[0] = _le(buf, body + 2, 8)
            row[1] = symbol
            row[2] = kind
            row[3] = buf[body + 1]
            row[8] = capture
            if (kind == 97 or kind == 77) and length >= 38:          # a, M
                row[4] = _le(buf, body + 18, 8)
                row[5] = _le(buf, body + 26, 4)
                row[6] = _le(buf, body + 30, 8)
            elif kind == 82 and length >= 26:                          # R
                row[4] = _le(buf, body + 18, 8)
            elif kind == 76 and length >= 46:                          # L
                row[4] = _le(buf, body + 18, 8)
                row[5] = _le(buf, body + 26, 4)
                row[6] = _le(buf, body + 30, 8)
                row[7] = _le(buf, body + 38, 8)
            elif (kind == 84 or kind == 66) and length >= 38:          # T, B
                row[5] = _le(buf, body + 18, 4)
                row[6] = _le(buf, body + 22, 8)
                row[7] = _le(buf, body + 30, 8)
            count += 1
            counters[6] += 1
        position = body + length
    return count


@numba.njit(cache=True)
def _scan(buf, start, end, keep, out, counters, state):
    """Walk little-endian pcapng blocks in ``buf[start:end]``.

    Returns ``(next_position, count)``; stops before an incomplete block or a
    block whose messages might not fit in ``out`` (a message takes at least 12
    bytes with its length prefix, so a block holds at most ``total // 12``).
    ``state[0]`` is the next expected IEX-TP sequence number, ``state[1]`` the
    Ethernet link flag.
    """
    position = start
    count = 0
    while position + 12 <= end:
        block_type = _le(buf, position, 4)
        total = _le(buf, position + 4, 4)
        if total < 12 or position + total > end or count + total // 12 > out.shape[0]:
            break
        counters[0] += 1
        if block_type == 1:                       # interface description
            state[1] = 1 if _le(buf, position + 8, 2) == 1 else 2
        elif block_type == 6 or block_type == 3:  # enhanced / simple packet
            counters[1] += 1
            if block_type == 6:
                capture = (_le(buf, position + 12, 4) << 32) | _le(buf, position + 16, 4)
                caplen = _le(buf, position + 20, 4)
                data = position + 28
            else:
                capture = np.int64(0)
                caplen = total - 16
                data = position + 12
            stop = data + caplen
            if caplen < 42 or stop > position + total - 4:   # Ethernet+IPv4+UDP, in the block
                counters[9] += 1
                position += total
                continue
            ethertype = _le(buf, data + 12, 1) << 8 | _le(buf, data + 13, 1)
            ip = data + 14
            if ethertype == 0x8100:
                ethertype = _le(buf, data + 16, 1) << 8 | _le(buf, data + 17, 1)
                ip = data + 18
            if state[1] != 1 or ethertype != 0x0800 or ip + 20 > stop or buf[ip + 9] != 17:
                counters[2] += 1
            else:
                udp = ip + (buf[ip] & 0x0F) * 4
                if udp + 8 > stop:
                    counters[9] += 1
                else:
                    count = _segment(buf, udp + 8, stop, capture, keep, out, count,
                                     counters, state)
        position += total
    return position, count


def _block_length(data, position):
    return int.from_bytes(data[position + 4:position + 8], "little")


class DeepPlusScanner:
    """Incrementally decode a DEEP+ pcapng byte stream into raw rows.

    ``symbols`` are the tickers to keep; ``feed`` accepts arbitrary chunk
    boundaries and returns an ``(n, len(RAW_FIELDS))`` int64 array of the kept
    messages, in feed order.
    """

    def __init__(self, symbols, capacity=1 << 20):
        self._keep = np.array([stock_code(s) for s in symbols], dtype=np.int64)
        self._out = np.zeros((capacity, len(RAW_FIELDS)), dtype=np.int64)
        self.counters = np.zeros(len(SCAN_COUNTERS), dtype=np.int64)
        self._state = np.zeros(2, dtype=np.int64)
        self._pending = b""
        self._started = False
        self.bytes_consumed = 0

    def feed(self, chunk):
        data = self._pending + bytes(chunk)
        if not self._started and len(data) >= 12:
            if data[:4] != b"\x0a\x0d\x0d\x0a" or data[8:12] != b"\x4d\x3c\x2b\x1a":
                raise ValueError("not a little-endian pcapng stream")
            self._started = True
        buf = np.frombuffer(data, dtype=np.uint8)
        position, parts = 0, []
        while True:
            position, count = _scan(buf, position, len(buf), self._keep, self._out,
                                    self.counters, self._state)
            parts.append(self._out[:count].copy())
            if position + 12 > len(buf) or _block_length(data, position) > len(buf) - position:
                break
            if count == 0:   # a complete block was refused: malformed, or too large
                raise ValueError(f"pcapng block at stream offset "
                                 f"{self.bytes_consumed + position} is malformed or larger "
                                 f"than the row buffer")
        if self._state[1] == 2:
            raise ValueError("pcapng interface is not Ethernet")
        self._pending = data[position:]
        self.bytes_consumed += position
        return np.concatenate(parts) if parts else self._out[:0].copy()

    def finish(self):
        if self._pending:
            raise ValueError(f"pcapng stream ends with {len(self._pending)} trailing bytes")
        return dict(zip(SCAN_COUNTERS, (int(v) for v in self.counters)))


@dataclass
class _Resting:
    ref: int
    side: int
    shares: int
    price: int


@dataclass
class DeepPlusConverter:
    """Translate one symbol's raw DEEP+ rows into itch-v1 event rows."""

    symbol: str
    day: str
    locate: int = 1
    quality: dict = field(default_factory=lambda: dict.fromkeys(QUALITY_FIELDS, 0))

    def __post_init__(self):
        self._midnight = eastern_midnight_epoch_ns(self.day)
        self._stock = stock_code(self.symbol)
        self._book = {}          # IEX order id -> _Resting
        self._next_ref = 1
        self._rows = []

    def _emit(self, epoch_ns, kind, side=0, ref=0, new_ref=0, shares=0, price=0, match=0,
              aux=0, stock=0):
        self._rows.append((epoch_ns - self._midnight, self.locate, kind, side, ref, new_ref,
                           shares, price, match, aux, stock))

    def _ref(self):
        ref = self._next_ref
        self._next_ref += 1
        return ref

    def feed(self, raw):
        q = self.quality
        for ts, _, kind, flag, order_id, size, price, trade_id, _ in np.asarray(raw).tolist():
            q["messages"] += 1
            if kind == 83:                                            # S
                code = _SYSTEM_EVENTS.get(flag)
                if code is not None:
                    q["system_events"] += 1
                    self._emit(ts, SYSTEM_EVENT, aux=code)
            elif kind == 72:                                          # H
                q["trading_status"] += 1
                self._emit(ts, TRADING_ACTION, aux=_TRADING_STATUS.get(flag, flag),
                           stock=self._stock)
            elif kind == 97:                                          # a
                self._add(ts, flag, order_id, size, price)
            elif kind == 77:                                          # M
                self._modify(ts, flag, order_id, size, price)
            elif kind == 82:                                          # R
                order = self._book.pop(order_id, None)
                if order is None:
                    q["unknown_reference"] += 1
                    continue
                q["deletes"] += 1
                self._emit(ts, DELETE, ref=order.ref)
            elif kind == 76:                                          # L
                self._execute(ts, order_id, size, price, trade_id)
            elif kind == 84:                                          # T
                q["nondisplayed_trades"] += 1
                self._emit(ts, TRADE, shares=size, price=price, match=trade_id,
                           stock=self._stock)
            elif kind == 66:                                          # B
                q["trade_breaks"] += 1
                self._emit(ts, BROKEN_TRADE, match=trade_id)
            elif kind == 67:                                          # C
                q["clear_book"] += 1
                for order in self._book.values():
                    q["clear_book_deleted"] += 1
                    self._emit(ts, DELETE, ref=order.ref)
                self._book.clear()
            else:
                q["ignored_types"] += 1

    def _add(self, ts, flag, order_id, size, price):
        q = self.quality
        side = _SIDES.get(flag)
        if side is None or size <= 0:
            q["ignored_types"] += 1
            return
        if order_id in self._book:
            q["duplicate_add"] += 1
            self._emit(ts, DELETE, ref=self._book.pop(order_id).ref)
        order = _Resting(self._ref(), side, size, price)
        self._book[order_id] = order
        q["adds"] += 1
        self._emit(ts, ADD, side=side, ref=order.ref, shares=size, price=price,
                   stock=self._stock)

    def _modify(self, ts, flag, order_id, size, price):
        q = self.quality
        order = self._book.get(order_id)
        if order is None:
            q["unknown_reference"] += 1
            return
        keep = bool(flag & 1)
        if size == order.shares and price == order.price and keep:
            q["modify_noop"] += 1
            return
        if keep and price == order.price and 0 < size < order.shares:
            q["modify_kept_decrease"] += 1
            self._emit(ts, CANCEL, ref=order.ref, shares=order.shares - size)
            order.shares = size
            return
        if keep:
            q["modify_kept_other"] += 1
        else:
            q["modify_reset"] += 1
        if size <= 0:
            self._book.pop(order_id)
            self._emit(ts, DELETE, ref=order.ref)
            return
        new_ref = self._ref()
        self._emit(ts, REPLACE, ref=order.ref, new_ref=new_ref, shares=size, price=price)
        order.ref, order.shares, order.price = new_ref, size, price

    def _execute(self, ts, order_id, size, price, trade_id):
        q = self.quality
        order = self._book.get(order_id)
        if order is None:
            q["unknown_reference"] += 1
            return
        if size > order.shares:
            q["overfill"] += 1
            size = order.shares
        q["executions"] += 1
        if price != order.price:
            q["executions_price_differs"] += 1
            self._emit(ts, EXECUTED_WITH_PRICE, ref=order.ref, shares=size, price=price,
                       match=trade_id, aux=ord("Y"))
        else:
            self._emit(ts, EXECUTED, ref=order.ref, shares=size, match=trade_id)
        order.shares -= size
        if order.shares == 0:
            del self._book[order_id]

    def finish(self):
        """Return ``(rows, quality)``: event rows as an int64 array and the counters."""
        rows = np.asarray(self._rows, dtype=np.int64).reshape(-1, len(EVENT_FIELDS))
        quality = {**self.quality, "resting_at_end": len(self._book)}
        return rows, quality
