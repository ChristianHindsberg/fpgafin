"""Describe the simulator options a command ran with, for ``run_info.json``.

:func:`simulator_record` only DESCRIBES what a command passed to the queue
simulator, the protection actions, the depth walk and the must-complete saving;
it selects nothing and no simulation reads it. Its defaults mirror the frozen
``itch-v1`` contract, i.e. the keyword defaults of the simulation functions:

* ``sweep_cap`` (F2, T64): ``simulate_orders`` / ``protection_value``
  ``sweep_cap`` (``src/replay/itch_queue_sim.py``); off in ``itch-v1``.
* ``move_fix`` (F3, T64): ``protection_value`` ``move_fix``
  (``src/research/itch_protection.py``); off in ``itch-v1``.
* ``take_latency`` (F4, T64): the take-now and deadline takes are walked
  through the displayed depth at the order's arrival (``walked_takes`` in
  ``src/research/sim_fidelity.py`` passed to ``saving_half`` as
  ``take_now_half``/``deadline_take_half``) instead of priced at the
  decision-time touch; off in ``itch-v1``.
* ``shortfall_ticks`` (T68): ``walk_far_side`` / ``walk_consolidated``
  ``shortfall_ticks`` (``src/replay/book_depth.py``); 0 in ``itch-v1``.
* ``route_delays_ns`` (T76+): one inbound delay per other-venue book the walked
  takes route to (``Route`` values); empty in ``itch-v1`` (no routes).
* ``fee_regime`` (F5, T64): a ``FEE_REGIMES`` name from
  ``src/research/sim_fidelity.py`` (or a short description when a command
  sweeps fees); ``"contract"`` in ``itch-v1``.
* ``haircut_ticks`` (T68, T70): the flat per-take execution haircut applied
  after simulation; 0 in ``itch-v1``.

``preset`` is ``"itch-v1"`` when every option is at its default, ``"f2f4"``
when exactly F2 and F4 are on and every other option is at its default, and
``"custom"`` otherwise. Plain values in, a JSON-safe dict out.

:func:`saving_variant_record` names the options of the saving variants of
``src/commands/itch_saving_fidelity.py`` (``VARIANTS``: ``baseline`` is the
frozen simulator with touch-priced takes, ``f2f4`` is ``sweep_cap`` fills with
walked takes), which those commands select by component array key.
"""

ITCH_V1 = "itch-v1"
F2F4 = "f2f4"
CUSTOM = "custom"
CONTRACT_FEES = "contract"
# Mirrors src/commands/itch_saving_fidelity.py VARIANTS (saving_base / saving_walk_sweep).
SAVING_VARIANT_OPTIONS = {"baseline": {}, "f2f4": {"sweep_cap": True, "take_latency": True}}


def simulator_record(*, sweep_cap=False, move_fix=False, take_latency=False, shortfall_ticks=0,
                     route_delays_ns=(), fee_regime=CONTRACT_FEES, haircut_ticks=0.0):
    """JSON-safe record of the simulator options, with its ``preset`` name first."""
    delays = [int(d) for d in route_delays_ns]
    record = {"sweep_cap": bool(sweep_cap), "move_fix": bool(move_fix),
              "take_latency": bool(take_latency), "shortfall_ticks": int(shortfall_ticks),
              "routes": len(delays), "route_delays_ns": delays, "fee_regime": str(fee_regime),
              "haircut_ticks": float(haircut_ticks)}
    rest_default = (record["shortfall_ticks"] == 0 and not delays
                    and record["fee_regime"] == CONTRACT_FEES and record["haircut_ticks"] == 0)
    flags = (record["sweep_cap"], record["move_fix"], record["take_latency"])
    if rest_default and flags == (False, False, False):
        preset = ITCH_V1
    elif rest_default and flags == (True, False, True):
        preset = F2F4
    else:
        preset = CUSTOM
    return {"preset": preset, **record}


def saving_variant_record(variant, **options):
    """:func:`simulator_record` of a saving variant (``baseline`` or ``f2f4``) plus ``options``."""
    return simulator_record(**SAVING_VARIANT_OPTIONS[variant], **options)
