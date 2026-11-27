"""Co-simulation of rtl/risk_gate.sv (iverilog) against src/hardware/risk_gate_model.py."""
import random
import tempfile
import unittest
from pathlib import Path

from src.hardware.risk_gate_model import (
    DEPLOYED,
    REASON_KILLED,
    REASON_NAMES,
    REASON_NONE,
    Limits,
    RiskGate,
)
from tests.rtl_sim import requires_iverilog, simulate

ROOT = Path(__file__).resolve().parents[1]


def make_stream(rng, gate, cycles, *, valid_reports, shares_max, price_span, chaos=False):
    """Random per-cycle stimulus. Reports stay within what is open unless ``chaos``.

    ``gate`` is a model used only to know what is open; the stream is generated while
    stepping it, so the model state tracks the RTL state when they agree.
    """
    rows = []
    gate.reset()
    ref = gate.limits.reference_price
    for cycle in range(cycles):
        rst = cycle < 2 or rng.random() < 0.003
        kill_in = rng.random() < 0.004
        arm = rng.random() < 0.08
        req = fill = cancel = None
        if rng.random() < 0.5:
            near = rng.random() < 0.85
            price = max(0, ref + rng.randint(-price_span, price_span)) if near \
                else rng.randint(0, (1 << gate.price_bits) - 1)
            shares = rng.choice([0, 1, 100, 100, 100, rng.randint(1, shares_max),
                                 rng.randint(0, (1 << gate.share_bits) - 1)])
            req = (rng.random() < 0.5, shares, price)
        if rng.random() < 0.3:
            buy = rng.random() < 0.5
            room = gate.open_buy if buy else gate.open_sell
            if chaos:
                fill = (buy, rng.randint(0, (1 << gate.share_bits) - 1))
            elif valid_reports and room:
                fill = (buy, rng.randint(1, min(room, (1 << gate.share_bits) - 1)))
        if rng.random() < 0.2:
            buy = rng.random() < 0.5
            room = gate.open_buy if buy else gate.open_sell
            if chaos:
                cancel = (buy, rng.randint(0, (1 << gate.share_bits) - 1))
            elif valid_reports and room:
                used = fill[1] if fill is not None and fill[0] == buy else 0
                if room > used:
                    cancel = (buy, rng.randint(1, min(room - used,
                                                      (1 << gate.share_bits) - 1)))
        if rst:
            gate.reset()
        else:
            gate.step(req=req, fill=fill, cancel=cancel, kill_in=kill_in, arm=arm)
        rows.append((rst, kill_in, arm, req, fill, cancel, gate.verdict, gate.killed,
                     gate.position, gate.open_buy, gate.open_sell))
    return rows


def hex_line(row):
    """flags and the four values as hex fields for $fscanf."""
    rst, kill_in, arm, req, fill, cancel = row[:6]
    rb, rs, rp = req if req is not None else (False, 0, 0)
    fb, fs = fill if fill is not None else (False, 0)
    cb, cs = cancel if cancel is not None else (False, 0)
    flags = (rst | kill_in << 1 | arm << 2 | (req is not None) << 3 | rb << 4
             | (fill is not None) << 5 | fb << 6 | (cancel is not None) << 7 | cb << 8)
    return f"{flags:x} {rs:x} {rp:x} {fs:x} {cs:x}"


@requires_iverilog
class RiskGateCosimTests(unittest.TestCase):
    def cosim(self, seed, limits, cycles=6000, *, widths=DEPLOYED, valid_reports=True,
              shares_max=400, price_span=300, chaos=False):
        rng = random.Random(seed)
        w = widths
        model = RiskGate(limits, share_bits=w["share_bits"], price_bits=w["price_bits"],
                         position_bits=w["position_bits"], token_bits=w["token_bits"],
                         rate_burst=w["rate_burst"], rate_period=w["rate_period"])
        rows = make_stream(rng, model, cycles, valid_reports=valid_reports,
                           shares_max=shares_max, price_span=price_span, chaos=chaos)
        sb, pb, qb = w["share_bits"], w["price_bits"], w["position_bits"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "stim.txt").write_text("\n".join(hex_line(r) for r in rows) + "\n")
            (root / "tb.sv").write_text(f"""
module tb;
  logic clk = 0, rst = 1, kill_in = 0, arm = 0;
  logic req_valid = 0, req_buy = 0, fill_valid = 0, fill_buy = 0, cancel_valid = 0;
  logic cancel_buy = 0;
  logic [{sb - 1}:0] req_shares = 0, fill_shares = 0, cancel_shares = 0;
  logic [{pb - 1}:0] req_price = 0;
  logic [{sb - 1}:0] max_order_shares = {limits.max_order_shares};
  logic [{qb - 2}:0] max_position = {limits.max_position};
  logic [{sb + pb - 1}:0] max_notional = {limits.max_notional};
  logic [{pb - 1}:0] reference_price = {limits.reference_price};
  logic [{pb - 1}:0] price_band = {limits.price_band};
  logic out_valid, out_accept, killed;
  logic [7:0] out_reason;
  logic signed [{qb - 1}:0] position;
  logic [{qb - 1}:0] open_buy, open_sell;
  logic [15:0] flags;
  logic [{sb - 1}:0] rs, fs, cs;
  logic [{pb - 1}:0] rp;
  integer i, out, inp, status;
  risk_gate #(.SHARE_BITS({sb}), .PRICE_BITS({pb}), .POSITION_BITS({qb}),
              .TOKEN_BITS({w["token_bits"]}), .RATE_BURST({w["rate_burst"]}),
              .RATE_PERIOD({w["rate_period"]})) dut (.*);
  always #5 clk = ~clk;
  initial begin
    inp = $fopen("stim.txt", "r");
    out = $fopen("out.txt", "w");
    for (i = 0; i < {len(rows)}; i = i + 1) begin
      status = $fscanf(inp, "%h %h %h %h %h", flags, rs, rp, fs, cs);
      rst = flags[0]; kill_in = flags[1]; arm = flags[2];
      req_valid = flags[3]; req_buy = flags[4]; req_shares = rs; req_price = rp;
      fill_valid = flags[5]; fill_buy = flags[6]; fill_shares = fs;
      cancel_valid = flags[7]; cancel_buy = flags[8]; cancel_shares = cs;
      @(posedge clk);
      #1;
      $fdisplay(out, "%0d %0d %0d %0d %0d %0d %0d", out_valid, out_accept, out_reason,
                killed, position, open_buy, open_sell);
    end
    $fclose(out);
    $finish;
  end
endmodule
""")
            simulate(root, [ROOT / "rtl" / "risk_gate.sv", "tb.sv"], check=True)
            got = [tuple(int(v) for v in line.split())
                   for line in (root / "out.txt").read_text().splitlines()]
        self.assertEqual(len(got), len(rows))
        reasons = set()
        for index, (row, hw) in enumerate(zip(rows, got)):
            verdict, killed, position, open_buy, open_sell = row[6:11]
            want = (int(verdict.out_valid), int(verdict.out_accept), verdict.out_reason,
                    int(killed), position, open_buy, open_sell)
            self.assertEqual(hw, want, f"seed {seed} cycle {index}")
            if verdict.out_valid:
                reasons.add(verdict.out_reason)
        return reasons, sum(1 for r in rows if r[6].out_accept)

    def test_deployed_widths_every_reason(self):
        limits = Limits(max_order_shares=500, max_position=300, max_notional=500 * 100_300,
                        reference_price=100_000, price_band=200)
        seen, accepted = set(), 0
        for seed in range(4):
            reasons, n = self.cosim(seed, limits)
            seen |= reasons
            accepted += n
        self.assertGreater(accepted, 50)
        self.assertEqual(seen, set(REASON_NAMES), f"reasons exercised: {sorted(seen)}")

    def test_tight_rate_bucket(self):
        widths = dict(DEPLOYED, rate_burst=3, rate_period=7)
        limits = Limits(300, 100_000, 10**12, 5_000, 10**6)
        reasons, accepted = self.cosim(11, limits, widths=widths)
        self.assertIn(6, reasons)
        self.assertGreater(accepted, 50)

    def test_small_widths_with_wrapping_reports(self):
        widths = {"share_bits": 8, "price_bits": 8, "position_bits": 12, "token_bits": 3,
                  "rate_burst": 5, "rate_period": 13}
        limits = Limits(200, 1500, 20_000, 128, 100)
        for seed in range(3):
            self.cosim(seed, limits, widths=widths, chaos=True, shares_max=255,
                       price_span=120)

    def test_idle_advance_matches_stepping(self):
        rng = random.Random(3)
        limits = Limits(500, 10_000, 10**12, 100_000, 10**6)
        for _ in range(200):
            a = RiskGate(limits, rate_burst=4, rate_period=17)
            b = RiskGate(limits, rate_burst=4, rate_period=17)
            for gate in (a, b):
                gate.step(arm=True)
            for _ in range(rng.randint(0, 6)):
                req = (True, 100, 100_000)
                a.step(req=req)
                b.step(req=req)
            n = rng.randint(0, 120)
            a.advance(n)
            for _ in range(n):
                b.step()
            self.assertEqual((a.tokens, a.refill_timer), (b.tokens, b.refill_timer))

    def test_model_basics(self):
        gate = RiskGate(Limits(500, 1000, 10**9, 100_000, 1000))
        self.assertEqual(gate.step(req=(True, 100, 100_000)).out_reason, REASON_KILLED)
        gate.step(arm=True)
        self.assertEqual(gate.step(req=(True, 100, 100_000)).out_reason, REASON_NONE)
        self.assertEqual(gate.open_buy, 100)


if __name__ == "__main__":
    unittest.main()
