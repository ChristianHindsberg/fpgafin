"""Which pre-registered test a report run is (plain values in, plain values out).

A confirmatory report is only confirmatory on the days its card fixed. These
helpers let a report name the card whose day set it ran, and mark its verdicts
exploratory when the days were overridden, so a subset run cannot read as the
pre-registered test.
"""


def registered_card(days, registered):
    """The card whose fixed day set equals ``days`` (order-free), or None.

    ``registered`` maps a card name to its tuple of days.
    """
    wanted = set(days)
    return next((card for card, fixed in registered.items() if set(fixed) == wanted), None)


def mark_exploratory(verdict):
    """A copy of one verdict dict with its status moved to ``criteria_status``."""
    return {**verdict, "criteria_status": verdict.get("status"), "status": "exploratory"}
