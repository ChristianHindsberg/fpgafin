"""Integer reference model of ``rtl/risk_gate.sv`` (no clock, no I/O).

Bit-exact with the RTL at any widths: every register wraps at its RTL width, the
checks use the RTL's one-bit-wider signed sums, and the reject reason follows the
RTL priority killed > size > notional > band > position > rate. One call to
:meth:`RiskGate.step` is one clock edge; it returns the registered outputs the RTL
shows after that edge (``out_valid``, ``out_accept``, ``out_reason``), so a request
presented in step *t* is answered by the value returned from step *t*, which is
what the RTL drives in the following cycle. :meth:`RiskGate.advance` fast-forwards
idle cycles in closed form (token refill) for replays that span many cycles.

The model proves nothing about the formal assumptions: reports larger than what is
open wrap modulo the register width exactly as the RTL does.
"""
from __future__ import annotations

from dataclasses import dataclass

REASON_NONE = 0
REASON_KILLED = 1
REASON_SIZE = 2
REASON_NOTIONAL = 3
REASON_PRICE_BAND = 4
REASON_POSITION = 5
REASON_RATE = 6
REASON_NAMES = {0: "accepted", 1: "killed", 2: "size", 3: "notional", 4: "band",
                5: "position", 6: "rate"}

# Parameters of the gate instance in rtl/itch_decision_engine.sv.
DEPLOYED = {"share_bits": 32, "price_bits": 32, "position_bits": 40, "token_bits": 8,
            "rate_burst": 16, "rate_period": 5000}


@dataclass(frozen=True)
class Limits:
    """The gate's configuration inputs (held stable while armed)."""
    max_order_shares: int
    max_position: int
    max_notional: int
    reference_price: int
    price_band: int


@dataclass(frozen=True)
class Verdict:
    """Registered outputs after a clock edge."""
    out_valid: bool
    out_accept: bool
    out_reason: int


def _signed(value: int, bits: int) -> int:
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


class RiskGate:
    def __init__(self, limits: Limits, *, share_bits=32, price_bits=32, position_bits=40,
                 token_bits=8, rate_burst=16, rate_period=5000):
        self.limits = limits
        self.share_bits, self.price_bits = share_bits, price_bits
        self.position_bits, self.token_bits = position_bits, token_bits
        self.rate_burst, self.rate_period = rate_burst, rate_period
        self._pmask = (1 << position_bits) - 1
        self.reset()

    # -- state ---------------------------------------------------------------
    def reset(self):
        """One clock edge with ``rst`` high."""
        self.killed = True
        self.position = 0            # signed, position_bits
        self.long_exposure = 0       # signed
        self.short_exposure = 0      # signed
        self.open_buy = 0            # unsigned
        self.open_sell = 0
        self.tokens = self.rate_burst & ((1 << self.token_bits) - 1)
        self.refill_timer = 0
        self.verdict = Verdict(False, False, REASON_KILLED)
        return self.verdict

    # -- combinational view of the current inputs ------------------------------
    def evaluate(self, buy: bool, shares: int, price: int) -> int:
        """Reject reason (0 = would be accepted) for a request in the current state."""
        lim = self.limits
        bits = self.position_bits + 1
        extra = (shares & self._pmask) if buy else 0
        long_after = _signed(self.long_exposure + extra, bits)
        extra = 0 if buy else (shares & self._pmask)
        short_after = _signed(self.short_exposure + extra, bits)
        limit_wide = lim.max_position
        notional = (shares * price) & ((1 << (self.share_bits + self.price_bits)) - 1)
        distance = abs(price - lim.reference_price)
        if self.killed:
            return REASON_KILLED
        if not (shares != 0 and shares <= lim.max_order_shares):
            return REASON_SIZE
        if notional > lim.max_notional:
            return REASON_NOTIONAL
        if distance > lim.price_band:
            return REASON_PRICE_BAND
        if not (long_after <= limit_wide and short_after <= limit_wide):
            return REASON_POSITION
        if self.tokens == 0:
            return REASON_RATE
        return REASON_NONE

    # -- one clock edge --------------------------------------------------------
    def step(self, *, req=None, fill=None, cancel=None, kill_in=False, arm=False) -> Verdict:
        """Advance one clock. ``req=(buy, shares, price)``, ``fill``/``cancel=(buy, shares)``."""
        pm = self._pmask
        req_valid = req is not None
        buy, shares, price = req if req_valid else (False, 0, 0)
        shares &= (1 << self.share_bits) - 1
        price &= (1 << self.price_bits) - 1
        reason = self.evaluate(buy, shares, price) if req_valid else None
        if not req_valid:
            # reason is still computed in the RTL, but accept requires req_valid
            reason = self.evaluate(False, 0, 0)
        accept = req_valid and reason == REASON_NONE

        f_buy, f_shares = (fill if fill is not None else (False, 0))
        c_buy, c_shares = (cancel if cancel is not None else (False, 0))
        f_shares &= (1 << self.share_bits) - 1
        c_shares &= (1 << self.share_bits) - 1
        f_on, c_on = fill is not None, cancel is not None
        add_buy = shares if (accept and buy) else 0
        add_sell = shares if (accept and not buy) else 0
        fb = f_shares if (f_on and f_buy) else 0
        fs = f_shares if (f_on and not f_buy) else 0
        cb = c_shares if (c_on and c_buy) else 0
        cs = c_shares if (c_on and not c_buy) else 0

        if kill_in:
            killed = True
        elif arm:
            killed = False
        else:
            killed = self.killed
        open_buy = (self.open_buy + add_buy - fb - cb) & pm
        open_sell = (self.open_sell + add_sell - fs - cs) & pm
        if f_on:
            position = _signed(self.position + (f_shares if f_buy else -f_shares),
                               self.position_bits)
        else:
            position = self.position
        long_exposure = _signed(self.long_exposure + add_buy - fs - cb, self.position_bits)
        short_exposure = _signed(self.short_exposure + add_sell - fb - cs, self.position_bits)

        tick = self.refill_timer == self.rate_period - 1
        tokens = self.tokens
        tmask = (1 << self.token_bits) - 1
        if tick:
            if accept:
                pass
            elif tokens < (self.rate_burst & tmask):
                tokens = (tokens + 1) & tmask
        elif accept:
            tokens = (tokens - 1) & tmask
        timer = 0 if tick else self.refill_timer + 1

        self.killed, self.open_buy, self.open_sell = killed, open_buy, open_sell
        self.position, self.long_exposure, self.short_exposure = (
            position, long_exposure, short_exposure)
        self.tokens, self.refill_timer = tokens, timer
        self.verdict = Verdict(req_valid, accept, reason if req_valid else REASON_NONE)
        return self.verdict

    def advance(self, cycles: int):
        """``cycles`` idle clock edges (no request, report, kill or arm), in closed form."""
        if cycles <= 0:
            return
        total = self.refill_timer + cycles
        wraps = total // self.rate_period
        cap = self.rate_burst & ((1 << self.token_bits) - 1)
        if self.tokens < cap:
            self.tokens = min(cap, self.tokens + wraps)
        self.refill_timer = total % self.rate_period
        self.verdict = Verdict(False, False, REASON_NONE)
