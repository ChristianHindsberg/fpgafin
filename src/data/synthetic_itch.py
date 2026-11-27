"""Synthetic single-symbol ITCH session (random but valid), for tests and validation runs."""

import random

from src.data.itch import ItchScanner, encode_message, events_as_columns, frame

OPEN = 34_200_000_000_000
CLOSE = 57_600_000_000_000


def synthetic_day(seed=3, events=4_000):
    """A random but valid single-symbol session around $10.00-$10.02."""
    rng = random.Random(seed)
    m = lambda kind, t, **f: encode_message(kind, locate=0 if kind == "S" else 1,  # noqa: E731
                                            timestamp_ns=t, **f)
    messages = [m("S", 1, event="O"), m("R", 2, symbol="SYN"),
                m("H", 3, symbol="SYN", state="T"), m("S", OPEN, event="Q")]
    live = {}
    ref = 1
    t = OPEN + 1_000
    for price, side in ((100_000, "B"), (99_900, "B"), (100_200, "S"), (100_300, "S")):
        for _ in range(3):
            messages.append(m("A", t, ref=ref, side=side, shares=100, symbol="SYN",
                              price=price))
            live[ref] = (side, price, 100)
            ref += 1
            t += 1_000
    for _ in range(events):
        t += rng.choice((1, 10, 1_000, 50_000, 2_000_000))
        action = rng.random()
        if action < 0.45 or len(live) < 8:
            side = rng.choice("BS")
            price = rng.choice((100_000, 99_900, 99_800)) if side == "B" \
                else rng.choice((100_200, 100_300, 100_400))
            shares = rng.choice((100, 200, 300))
            messages.append(m("A", t, ref=ref, side=side, shares=shares, symbol="SYN",
                              price=price))
            live[ref] = (side, price, shares)
            ref += 1
        else:
            target = rng.choice(sorted(live))
            side, price, shares = live[target]
            if action < 0.75:
                messages.append(m("D", t, ref=target))
                del live[target]
            else:
                amount = min(shares, rng.choice((100, 200)))
                messages.append(m("E", t, ref=target, shares=amount))
                if amount == shares:
                    del live[target]
                else:
                    live[target] = (side, price, shares - amount)
    messages.append(m("S", CLOSE, event="M"))
    scanner = ItchScanner(locates=[1])
    rows = scanner.feed(frame(messages))
    scanner.finish()
    return events_as_columns(rows)
