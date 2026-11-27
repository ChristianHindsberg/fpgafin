"""Execution haircut on the saving model's takes (the ``short_k*`` scenarios).

Plain values in and out. A haircut of k ticks per share is added to every take;
``short_k0.5`` (shortfall-priced depth walks plus k = 0.5) is one of the
scenarios that ``src/commands/itch_saving_fresh.py`` scores. Savings are half
price(4) units x shares; one tick on 100 shares is ``2 * TICK * 100``.
"""

import numpy as np

from .contract_itch import TICK


def haircut_half_per_share(ticks, tick=TICK):
    """Half units per share of a ``ticks`` haircut; must be an integer."""
    value = 2 * tick * ticks
    if value != int(value):
        raise ValueError(f"a {ticks}-tick haircut is not a whole half unit")
    return int(value)


def haircut_saving(saving, filled, covered, rejected, ticks, *, tick=TICK):
    """Saving with a ``ticks`` market-impact haircut on every take.

    Take-now pays the haircut on all its shares and posting pays it on the
    deadline take of the unfilled shares, so the saving (take-now minus post)
    moves by ``haircut * filled``. Uncovered and rejected candidates keep their
    saving (0: a rejected post takes now on both legs).
    """
    per_share = haircut_half_per_share(ticks, tick)
    saving = np.asarray(saving, dtype=np.int64)
    live = np.asarray(covered, dtype=bool) & ~np.asarray(rejected, dtype=bool)
    return np.where(live, saving + per_share * np.asarray(filled, dtype=np.int64), saving)
